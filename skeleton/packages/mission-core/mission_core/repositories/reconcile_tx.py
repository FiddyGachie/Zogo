"""SQL binding of ``ReconcileTx``. Every statement runs in the caller's scoped transaction.

The caller opens the transaction with ``scoped_transaction`` (tenant and app set with
``set_config(..., true)`` first, pooler compatible, nothing session-level). Tenant and app are in
every WHERE clause as well, so isolation does not rest on RLS alone. UUIDs are bound as text and
cast in SQL, so a transaction pooler needs no parameter type inference.

The mission row is read ``FOR UPDATE``, so two reconciliations of one mission serialise and the
second sees ``mission_not_in_needs_attention``. Membership is read through
``platform.memberships_for_subject``. Whether the application database role holds EXECUTE on that
function is a deployment fact that only an integration run can show.
"""

# ruff: noqa: S608
# Only module constants (_SCOPE) are joined into statements. Every value is bound.
from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from uuid import UUID

from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.domain.models import (
    IntentStatus,
    MissionState,
    MissionVersionConflict,
    StateReason,
    Trigger,
)
from mission_core.domain.transitions import M20_STATES, GuardInputs, transition
from mission_core.repositories.action_store import _INTENT_COLUMNS, _intent
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    AuditAction,
    AuditEventStore,
    MissionEventStore,
)
from mission_core.services.action_executor import IntentRecord
from mission_core.services.cancel_ports import (
    CancelActor,
    CancelCommand,
    CancelMission,
    CancelResult,
    CancelTx,
)
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_cancel import EvidenceFact
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileMission,
    ReconcileResult,
    ReconcileTx,
)
from mission_core.services.terminal_hooks import VerificationSummary

_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
_ALLOWED_FROM = ("intended", "unresolved")


class SqlReconcileTx:
    def __init__(
        self,
        session: Session,
        tenant_id: UUID,
        app_id: str,
        redactor: Redactor | None = None,
        terminal_hook_max_attempts: int = 3,
    ) -> None:
        self._terminal_hook_max_attempts = terminal_hook_max_attempts
        self._session = session
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._redactor = redactor or Redactor()

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": str(self._tenant_id), "app_id": self._app_id}

    # ------------------------------------------------------------------ reads

    def load_mission(self, mission_id: UUID) -> ReconcileMission | None:
        row = self._session.execute(
            text(
                "SELECT state, state_reason, mission_type, (SELECT count(*) "
                "FROM platform.mission_task t WHERE t.mission_id = m.mission_id "
                "AND t.tenant_id = m.tenant_id AND t.app_id = m.app_id) "
                "FROM platform.mission m WHERE m.mission_id = CAST(:mission_id AS uuid) "
                "AND m.tenant_id = CAST(:tenant_id AS uuid) AND m.app_id = :app_id "
                "FOR UPDATE OF m"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).first()
        if row is None:
            return None
        return ReconcileMission(
            mission_id=mission_id,
            tenant_id=self._tenant_id,
            app_id=self._app_id,
            mission_type=str(row[2]),
            state=MissionState(str(row[0])),
            state_reason=str(row[1]),
            task_count=int(row[3]),
        )

    def membership_role(self, issuer: str, subject: str) -> str | None:
        row = self._session.execute(
            text(
                "SELECT role FROM platform.memberships_for_subject(:issuer, :subject) "
                "WHERE tenant_id = CAST(:tenant_id AS uuid)"
            ),
            {"issuer": issuer, "subject": subject, "tenant_id": str(self._tenant_id)},
        ).first()
        return None if row is None else str(row[0])

    def open_intents(self, mission_id: UUID) -> list[IntentRecord]:
        rows = self._session.execute(
            text(
                f"SELECT {_INTENT_COLUMNS} FROM platform.action_intent "  # noqa: S608 (constants)
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND status IN ('intended', 'unresolved') ORDER BY created_at, intent_id "
                "FOR UPDATE"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).all()
        return [_intent(row) for row in rows]

    def evidence(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> list[EvidenceFact]:
        if not evidence_ids:
            return []
        rows = self._session.execute(
            text(
                "SELECT CAST(evidence_id AS text), label, provenance "
                "FROM platform.evidence_item "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND CAST(evidence_id AS text) = ANY(:ids)"
            ),
            {
                **self._scope(),
                "mission_id": str(mission_id),
                "ids": [str(evidence_id) for evidence_id in evidence_ids],
            },
        ).all()
        facts: list[EvidenceFact] = []
        for row in rows:
            provenance: Any = row[2]
            if isinstance(provenance, str):
                provenance = json.loads(provenance)
            facts.append(
                EvidenceFact(
                    UUID(str(row[0])),
                    str(row[1]),
                    dict(provenance) if isinstance(provenance, dict) else {},
                )
            )
        return facts

    def stored_state(self, mission_id: UUID) -> MissionState:
        value = self._session.execute(
            text(
                "SELECT state FROM platform.mission WHERE mission_id = CAST(:mission_id AS uuid) "
                "AND " + _SCOPE
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).scalar_one()
        return MissionState(str(value))

    def verification_summary(self, mission_id: UUID) -> VerificationSummary:
        rows = self._session.execute(
            text(
                "SELECT result, count(*) FROM platform.verification_check "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " GROUP BY result"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).all()
        counts = {str(row[0]): int(row[1]) for row in rows}
        return VerificationSummary(
            passed=counts.get("passed", 0),
            failed=counts.get("failed", 0),
            skipped=counts.get("skipped", 0),
        )

    # ------------------------------------------------------------------ writes

    def finish_intent(self, intent_id: UUID, status: IntentStatus) -> bool:
        result = self._session.execute(
            text(
                "UPDATE platform.action_intent SET status = :status, updated_at = now() "
                "WHERE intent_id = CAST(:intent_id AS uuid) AND " + _SCOPE + " "
                "AND status = ANY(:allowed)"
            ),
            {
                **self._scope(),
                "intent_id": str(intent_id),
                "status": status.value,
                "allowed": list(_ALLOWED_FROM),
            },
        )
        return int(getattr(result, "rowcount", 0)) == 1

    def set_task_status(self, task_id: UUID, status: str) -> None:
        self._session.execute(
            text(
                "UPDATE platform.mission_task SET status = :status "
                "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE
            ),
            {**self._scope(), "task_id": str(task_id), "status": status},
        )

    def set_task_retry(self, task_id: UUID, retry: int) -> None:
        """Keep the reconciliation count in the ``input_ref`` envelope (no schema change)."""

        value = self._session.execute(
            text(
                "SELECT input_ref FROM platform.mission_task "
                "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE + " FOR UPDATE"
            ),
            {**self._scope(), "task_id": str(task_id)},
        ).scalar_one()
        data: dict[str, object] = {"v": 1, "seq": 0, "input": {}}
        if isinstance(value, str) and value:
            try:
                loaded = json.loads(value)
            except json.JSONDecodeError:
                loaded = None
            if isinstance(loaded, dict):
                data = loaded
        data["retry"] = retry
        self._session.execute(
            text(
                "UPDATE platform.mission_task SET input_ref = :input_ref "
                "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE
            ),
            {
                **self._scope(),
                "task_id": str(task_id),
                "input_ref": json.dumps(data, separators=(",", ":"), sort_keys=True),
            },
        )

    def cancel_open_tasks(self, mission_id: UUID) -> int:
        result = self._session.execute(
            text(
                "UPDATE platform.mission_task SET status = 'cancelled' "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND status IN ('pending', 'awaiting_approval', 'needs_attention')"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        )
        return int(getattr(result, "rowcount", 0))

    def withdraw_pending_approvals(self, mission_id: UUID) -> int:
        result = self._session.execute(
            text(
                "UPDATE platform.approval SET status = 'withdrawn', decided_at = now() "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND status = 'pending'"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        )
        return int(getattr(result, "rowcount", 0))

    def reset_terminal_hook_failures(self, mission_id: UUID) -> None:
        self._session.execute(
            text(
                "UPDATE platform.mission SET terminal_hook_failures = 0, "
                "version = version + 1, updated_at = now() "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        )

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        result = self._session.execute(
            text(
                "UPDATE platform.mission SET state = :new, state_reason = :reason, "
                "version = version + 1, updated_at = now() "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND state = :expected"
            ),
            {
                **self._scope(),
                "mission_id": str(mission_id),
                "new": new.value,
                "reason": reason,
                "expected": expected.value,
            },
        )
        if int(getattr(result, "rowcount", 0)) != 1:
            raise MissionVersionConflict("mission state changed")

    def append_event(
        self,
        mission_id: UUID,
        event_type: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None:
        MissionEventStore(self._session, self._tenant_id, self._app_id).append(
            mission_id,
            event_type,
            payload,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            "user",
            self._redactor,
        )

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None:
        AuditEventStore(self._session, self._tenant_id, self._app_id).record(
            self._tenant_id,
            self._app_id,
            mission_id,
            action,
            target_id,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            "user",
            payload,
            self._redactor,
        )

    def record_terminal_hook_failure(
        self, mission_id: UUID, hook_name: str, actor: ReconcileActor
    ) -> None:
        """R26.9 to R26.11: counter, event and audit (no payload content), then M20 at the limit.

        The mission row is locked first. When the counter reaches ``terminal_hook_max_attempts``
        and the mission is not already in ``needs_attention``, M20 moves it there with reason
        ``terminal_hook_failed`` in this same transaction. From ``needs_attention`` (M16, M17)
        only the counter, event and audit are written.
        """

        mission = self.load_mission(mission_id)  # FOR UPDATE
        if mission is None:
            return
        failures = int(
            self._session.execute(
                text(
                    "UPDATE platform.mission SET "
                    "terminal_hook_failures = terminal_hook_failures + 1, "
                    "version = version + 1, updated_at = now() "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                    "RETURNING terminal_hook_failures"
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).scalar_one()
        )
        payload: dict[str, object] = {"hook": hook_name}
        self.append_event(mission_id, "terminal_hook_failed", payload, actor)
        self.record_audit(
            mission_id, AuditAction.TERMINAL_HOOK_FAILED.value, str(mission_id), payload, actor
        )
        if mission.state not in M20_STATES or failures < self._terminal_hook_max_attempts:
            return
        target = transition(
            mission.state,
            Trigger.TERMINAL_HOOK_FAILED,
            GuardInputs(
                now=0.0,
                deadline_at=0.0,
                terminal_hook_failures=failures,
                terminal_hook_max_attempts=self._terminal_hook_max_attempts,
            ),
        )
        reason = StateReason.TERMINAL_HOOK_FAILED.value
        self.set_mission_state(mission_id, mission.state, target, reason)
        transition_payload: dict[str, object] = {
            "from": mission.state.value,
            "to": target.value,
            "reason": reason,
            "transition": "M20",
        }
        self.append_event(mission_id, "state_transition", transition_payload, actor)


class SqlCancelTx(SqlReconcileTx):
    """``SqlReconcileTx`` plus the cancellation reads and writes (Requirement 15)."""

    def load_cancel_mission(self, mission_id: UUID) -> CancelMission | None:
        base = self.load_mission(mission_id)  # locks the row FOR UPDATE
        if base is None:
            return None
        row = self._session.execute(
            text(
                "SELECT actor_issuer, actor_subject, cancel_requested_at IS NOT NULL "
                "FROM platform.mission WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).one()
        return CancelMission(
            mission_id=base.mission_id,
            tenant_id=base.tenant_id,
            app_id=base.app_id,
            mission_type=base.mission_type,
            state=base.state,
            state_reason=base.state_reason,
            task_count=base.task_count,
            actor_issuer=str(row[0]),
            actor_subject=str(row[1]),
            cancel_requested=bool(row[2]),
        )

    def mark_cancel_requested(self, mission_id: UUID) -> None:
        self._session.execute(
            text(
                "UPDATE platform.mission SET cancel_requested_at = now(), "
                "version = version + 1, updated_at = now() "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND cancel_requested_at IS NULL"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        )


TxContext = Callable[[], AbstractContextManager[ReconcileTx]]
CancelTxContext = Callable[[], AbstractContextManager[CancelTx]]


def reconcile_tx_opener(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    *,
    redactor: Redactor | None = None,
    session_hook: Callable[[Session], None] | None = None,
    terminal_hook_max_attempts: int = 3,
) -> TxContext:
    """Opener for ``MissionService.reconcile``: one scoped transaction per call.

    ``session_hook`` runs first in each transaction (integration tests use it for
    ``SET LOCAL ROLE`` after the migration role created the schema).
    """

    @contextmanager
    def opener() -> Iterator[ReconcileTx]:
        with scoped_transaction(engine, tenant_id, app_id) as session:
            if session_hook is not None:
                session_hook(session)
            yield SqlReconcileTx(session, tenant_id, app_id, redactor, terminal_hook_max_attempts)

    return opener


def cancel_tx_opener(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    *,
    redactor: Redactor | None = None,
    session_hook: Callable[[Session], None] | None = None,
    terminal_hook_max_attempts: int = 3,
) -> CancelTxContext:
    """Opener for ``MissionService.cancel``: one scoped transaction per call."""

    @contextmanager
    def opener() -> Iterator[CancelTx]:
        with scoped_transaction(engine, tenant_id, app_id) as session:
            if session_hook is not None:
                session_hook(session)
            yield SqlCancelTx(session, tenant_id, app_id, redactor, terminal_hook_max_attempts)

    return opener


class SqlMissionCanceller:
    """Route-facing adapter: binds an engine to ``MissionService.cancel`` per request."""

    def __init__(
        self,
        engine: Engine,
        service: MissionService,
        *,
        redactor: Redactor | None = None,
        session_hook: Callable[[Session], None] | None = None,
    ) -> None:
        self._engine = engine
        self._service = service
        self._redactor = redactor
        self._session_hook = session_hook

    def cancel(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult:
        opener = cancel_tx_opener(
            self._engine,
            tenant_id,
            app_id,
            redactor=self._redactor,
            session_hook=self._session_hook,
            terminal_hook_max_attempts=self._service.terminal_hook_max_attempts,
        )
        return self._service.cancel(opener, actor, mission_id, cmd)


class SqlMissionReconciler:
    """Route-facing adapter: binds an engine to ``MissionService.reconcile`` per request."""

    def __init__(
        self,
        engine: Engine,
        service: MissionService,
        *,
        redactor: Redactor | None = None,
        session_hook: Callable[[Session], None] | None = None,
    ) -> None:
        self._engine = engine
        self._service = service
        self._redactor = redactor
        self._session_hook = session_hook

    def reconcile(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult:
        opener = reconcile_tx_opener(
            self._engine,
            tenant_id,
            app_id,
            redactor=self._redactor,
            session_hook=self._session_hook,
            terminal_hook_max_attempts=self._service.terminal_hook_max_attempts,
        )
        return self._service.reconcile(opener, actor, mission_id, cmd)
