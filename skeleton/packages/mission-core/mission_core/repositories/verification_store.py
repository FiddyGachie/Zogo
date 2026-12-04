"""SQL ``VerificationStore`` (task 11.4).

Each method is one scoped transaction. In the worker the transaction is lease-fenced
(``leased_verification_store``), so a reclaimed worker raises ``StaleLeaseError`` and writes no
check. Tenant and app are set with ``set_config(..., true)`` first and appear in every WHERE
clause, so isolation does not rest on RLS alone. UUIDs are bound as text and cast in SQL.

``verification_check`` is insert-only for the application roles and unique on
``(mission_id, rule_id)``. ``save_checks`` uses ``ON CONFLICT DO NOTHING``: the first recorded
result of a rule is final. Expected and observed states pass through the ``Redactor`` before they
are stored.
"""

# ruff: noqa: S608
# Only the module constant _SCOPE is joined into statements. Every value is bound.
from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.services.fenced_tx import FencedTx, LeaseDispatch
from mission_core.services.runner_ports import CheckRecord, CheckStatus
from mission_core.services.verification_engine import RuleSpec

TxOpener = Callable[[], AbstractContextManager[Session]]

_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
_RESULTS: frozenset[str] = frozenset({"passed", "failed", "skipped"})


def _json(value: object, redactor: Redactor) -> str | None:
    if value is None:
        return None
    return json.dumps(redactor.redact(value), default=str, sort_keys=True)


def _status(value: object) -> CheckStatus:
    if value not in _RESULTS:
        raise ValueError("unknown verification result")
    return value  # type: ignore[return-value]


class SqlVerificationStore:
    def __init__(
        self,
        opener: TxOpener,
        tenant_id: UUID,
        app_id: str,
        *,
        redactor: Redactor | None = None,
    ) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._redactor = redactor or Redactor()

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": str(self._tenant_id), "app_id": self._app_id}

    def load_rules(self, mission_id: UUID) -> list[RuleSpec]:
        with self._opener() as session:
            rows = session.execute(
                text(
                    "SELECT rule_id, required, verifier, expected "
                    "FROM platform.mission_required_rule "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                    "ORDER BY rule_id"
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).all()
        return [RuleSpec(str(r[0]), bool(r[1]), str(r[2]), r[3]) for r in rows]

    def load_checks(self, mission_id: UUID) -> dict[str, CheckRecord]:
        with self._opener() as session:
            rows = session.execute(
                text(
                    "SELECT rule_id, required, result, expected, observed, reason, evidence_ids "
                    "FROM platform.verification_check "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).all()
        checks: dict[str, CheckRecord] = {}
        for row in rows:
            ids: Any = row[6] or []
            checks[str(row[0])] = CheckRecord(
                rule_id=str(row[0]),
                required=bool(row[1]),
                result=_status(row[2]),
                expected=row[3],
                observed=row[4],
                reason=None if row[5] is None else str(row[5]),
                evidence_ids=tuple(UUID(str(item)) for item in ids),
            )
        return checks

    def evidence_labels(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> dict[UUID, str]:
        if not evidence_ids:
            return {}
        with self._opener() as session:
            rows = session.execute(
                text(
                    "SELECT CAST(evidence_id AS text), label FROM platform.evidence_item "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                    "AND CAST(evidence_id AS text) = ANY(:ids)"
                ),
                {
                    **self._scope(),
                    "mission_id": str(mission_id),
                    "ids": [str(item) for item in evidence_ids],
                },
            ).all()
        return {UUID(str(row[0])): str(row[1]) for row in rows}

    def save_checks(self, mission_id: UUID, checks: Sequence[CheckRecord]) -> None:
        if not checks:
            return
        with self._opener() as session:
            for check in checks:
                session.execute(
                    text(
                        "INSERT INTO platform.verification_check (check_id, tenant_id, app_id, "
                        "mission_id, rule_id, required, expected, observed, result, reason, "
                        "evidence_ids) VALUES (CAST(:check_id AS uuid), "
                        "CAST(:tenant_id AS uuid), :app_id, CAST(:mission_id AS uuid), "
                        ":rule_id, :required, CAST(:expected AS json), CAST(:observed AS json), "
                        ":result, :reason, CAST(:evidence_ids AS json)) "
                        "ON CONFLICT (mission_id, rule_id) DO NOTHING"
                    ),
                    {
                        **self._scope(),
                        "check_id": str(uuid4()),
                        "mission_id": str(mission_id),
                        "rule_id": check.rule_id,
                        "required": check.required,
                        "expected": _json(check.expected, self._redactor),
                        "observed": _json(check.observed, self._redactor),
                        "result": check.result,
                        "reason": check.reason,
                        "evidence_ids": json.dumps([str(item) for item in check.evidence_ids]),
                    },
                )


def leased_verification_store(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    dispatch: LeaseDispatch,
    *,
    redactor: Redactor | None = None,
) -> SqlVerificationStore:
    """Store for one claimed Dispatch_Record. Every transaction is lease-fenced."""

    @contextmanager
    def opener() -> Iterator[Session]:
        with FencedTx(engine, tenant_id, app_id, dispatch).begin() as session:
            yield session

    return SqlVerificationStore(opener, tenant_id, app_id, redactor=redactor)
