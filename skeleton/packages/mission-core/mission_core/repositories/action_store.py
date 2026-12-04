"""SQL binding of ``ActionStore`` (task 8.1). One fenced, scoped transaction per method.

Pass ``leased_action_store`` an engine and a claimed dispatch: each method then runs through
``FencedTx`` (lease locked on open, rechecked before commit), so a reclaimed worker raises
``StaleLeaseError`` and writes nothing. Tenant and app are set first with ``set_config(..., true)``
and are in every WHERE clause as well. UUIDs are bound as text and cast in SQL.

Membership is read through ``platform.memberships_for_subject(issuer, subject)`` filtered by the
mission tenant (design, R29.3). Whether the worker database role holds EXECUTE on that function is
a deployment fact that only an integration run can show.
"""

# ruff: noqa: S608
# Only module constants (_SCOPE, _INTENT_COLUMNS) are joined into statements. Values are bound.
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import IntentStatus
from mission_core.repositories.approval_tx import SqlApprovalTx
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    AuditAction,
    AuditEventStore,
    MissionEventStore,
)
from mission_core.services.action_executor import IntentCommit, IntentRecord, NewIntent
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRecord,
    ApprovalService,
)
from mission_core.services.fenced_tx import FencedTx, LeaseDispatch

SYSTEM_ISSUER = "zogo-system"
DEFAULT_ACTOR_SUBJECT = "mission-worker"
TxOpener = Callable[[], AbstractContextManager[Session]]

_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
_INTENT_COLUMNS = (
    "CAST(intent_id AS text), CAST(mission_id AS text), CAST(task_id AS text), "
    "idempotency_key, action_hash, target, operation, status, CAST(approval_id AS text), "
    "expected_state"
)
_FINISH_FROM: dict[IntentStatus, tuple[str, ...]] = {
    IntentStatus.CONFIRMED_APPLIED: ("receipted",),
    IntentStatus.CONFIRMED_NOT_APPLIED: ("intended", "receipted"),
    IntentStatus.UNRESOLVED: ("intended",),
}


def _intent(row: Any) -> IntentRecord:
    expected = row[9]
    if isinstance(expected, str):
        expected = json.loads(expected)
    return IntentRecord(
        intent_id=UUID(str(row[0])),
        mission_id=UUID(str(row[1])),
        task_id=UUID(str(row[2])) if row[2] is not None else None,
        idempotency_key=str(row[3]),
        action_hash=str(row[4]),
        target=str(row[5]),
        operation=None if row[6] is None else str(row[6]),
        status=str(row[7]),
        approval_id=UUID(str(row[8])) if row[8] is not None else None,
        expected_state=dict(expected) if isinstance(expected, dict) else None,
    )


class SqlActionStore:
    def __init__(
        self,
        opener: TxOpener,
        tenant_id: UUID,
        app_id: str,
        *,
        redactor: Redactor | None = None,
        actor_subject: str = DEFAULT_ACTOR_SUBJECT,
    ) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._redactor = redactor or Redactor()
        self._actor = ActorIdentity(SYSTEM_ISSUER, actor_subject)
        self._approvals = ApprovalService()

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": str(self._tenant_id), "app_id": self._app_id}

    @contextmanager
    def _tx(self) -> Iterator[Session]:
        with self._opener() as session:
            yield session

    def _event(
        self,
        session: Session,
        mission_id: UUID,
        event_type: str,
        payload: dict[str, object],
        correlation_id: str,
    ) -> None:
        MissionEventStore(session, self._tenant_id, self._app_id).append(
            mission_id, event_type, payload, correlation_id, self._actor, "system", self._redactor
        )

    def _audit(
        self,
        session: Session,
        mission_id: UUID,
        action: AuditAction,
        target_id: str,
        correlation_id: str,
        payload: dict[str, object],
    ) -> None:
        AuditEventStore(session, self._tenant_id, self._app_id).record(
            self._tenant_id,
            self._app_id,
            mission_id,
            action.value,
            target_id,
            correlation_id,
            self._actor,
            "system",
            payload,
            self._redactor,
        )

    def _approval_actor(self, correlation_id: str) -> ApprovalActor:
        return ApprovalActor(
            IdentityKey(self._actor.issuer, self._actor.subject), "system", "system", correlation_id
        )

    # ------------------------------------------------------------------ reads

    def find_intent(self, key: str) -> IntentRecord | None:
        with self._tx() as session:
            return self._find(session, key)

    def _find(self, session: Session, key: str) -> IntentRecord | None:
        row = session.execute(
            text(
                f"SELECT {_INTENT_COLUMNS} FROM platform.action_intent "  # noqa: S608 (constants)
                "WHERE idempotency_key = :key AND " + _SCOPE
            ),
            {**self._scope(), "key": key},
        ).first()
        return None if row is None else _intent(row)

    def membership_role(self, issuer: str, subject: str) -> str | None:
        with self._tx() as session:
            row = session.execute(
                text(
                    "SELECT role FROM platform.memberships_for_subject(:issuer, :subject) "
                    "WHERE tenant_id = CAST(:tenant_id AS uuid)"
                ),
                {"issuer": issuer, "subject": subject, "tenant_id": str(self._tenant_id)},
            ).first()
        return None if row is None else str(row[0])

    def mission_requester(self, mission_id: UUID) -> IdentityKey:
        with self._tx() as session:
            row = session.execute(
                text(
                    "SELECT actor_issuer, actor_subject FROM platform.mission "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).first()
        if row is None:
            raise LookupError("mission not found in this tenant and app")
        return IdentityKey(str(row[0]), str(row[1]))

    def find_approval(self, task_id: UUID) -> ApprovalRecord | None:
        with self._tx() as session:
            row = session.execute(
                text(
                    "SELECT CAST(approval_id AS text) FROM platform.approval "
                    "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE + " "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {**self._scope(), "task_id": str(task_id)},
            ).first()
            if row is None:
                return None
            tx = SqlApprovalTx(session, self._tenant_id, self._app_id, self._redactor)
            return tx.get_approval(UUID(str(row[0])))

    # ------------------------------------------------------------------ writes

    def request_approval(self, record: ApprovalRecord, correlation_id: str) -> None:
        """Insert the pending approval. The runner applies M4 and sets the task status."""

        with self._tx() as session:
            tx = SqlApprovalTx(session, self._tenant_id, self._app_id, self._redactor)
            tx.insert_approval(record)
            actor = self._approval_actor(correlation_id)
            tx.append_event(
                record.mission_id,
                "approval_requested",
                {
                    "approval_id": str(record.approval_id),
                    "expires_at": record.expires_at.isoformat(),
                },
                actor,
            )
            tx.record_audit(
                record.mission_id,
                "approval_requested",
                str(record.approval_id),
                {
                    "action_hash": record.action_hash,
                    "tool_name": record.action_summary["tool_name"],
                },
                actor,
            )

    def commit_intent(
        self,
        intent: NewIntent,
        consume_hash: str | None,
        now: datetime,
        correlation_id: str,
    ) -> IntentCommit:
        with self._tx() as session:
            inserted = session.execute(
                text(
                    "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, "
                    "mission_id, task_id, idempotency_key, action_hash, target, operation, "
                    "status, approval_id, expected_state) VALUES (CAST(:intent_id AS uuid), "
                    "CAST(:tenant_id AS uuid), :app_id, CAST(:mission_id AS uuid), "
                    "CAST(:task_id AS uuid), :key, :action_hash, :target, :operation, "
                    "'intended', CAST(:approval_id AS uuid), CAST(:expected AS json)) "
                    "ON CONFLICT ON CONSTRAINT action_intent_idempotency DO NOTHING "
                    "RETURNING CAST(intent_id AS text)"
                ),
                {
                    **self._scope(),
                    "intent_id": str(intent.intent_id),
                    "mission_id": str(intent.mission_id),
                    "task_id": str(intent.task_id),
                    "key": intent.idempotency_key,
                    "action_hash": intent.action_hash,
                    "target": intent.target,
                    "operation": intent.operation,
                    "approval_id": None if intent.approval_id is None else str(intent.approval_id),
                    "expected": json.dumps(intent.expected_state, sort_keys=True),
                },
            ).first()
            if inserted is None:
                existing = self._find(session, intent.idempotency_key)
                if existing is None:
                    raise LookupError("intent vanished after a key conflict")
                return IntentCommit(False, existing)
            if intent.approval_id is not None:
                if consume_hash is None:
                    raise ValueError("an intent with an approval needs the current action hash")
                # Raises ApprovalRefusedError: the transaction rolls back, no intent is kept.
                self._approvals.consume(
                    SqlApprovalTx(session, self._tenant_id, self._app_id, self._redactor),
                    intent.approval_id,
                    consume_hash,
                    now,
                    self._approval_actor(correlation_id),
                )
            self._audit(
                session,
                intent.mission_id,
                AuditAction.ACTION_INTENT_RECORDED,
                str(intent.intent_id),
                correlation_id,
                {"idempotency_key": intent.idempotency_key, "action_hash": intent.action_hash},
            )
            created = self._find(session, intent.idempotency_key)
            if created is None:
                raise LookupError("intent not readable after insert")
            return IntentCommit(True, created)

    def commit_receipt(
        self,
        intent_id: UUID,
        provider_receipt_id: str | None,
        response_digest: str | None,
        responded_at: datetime,
        correlation_id: str,
    ) -> None:
        if provider_receipt_id is None and response_digest is None:
            raise ValueError("a receipt needs a provider receipt id or a response digest")
        with self._tx() as session:
            session.execute(
                text(
                    "INSERT INTO platform.action_receipt (receipt_id, tenant_id, app_id, "
                    "intent_id, provider_receipt_id, provider_response_digest, responded_at) "
                    "VALUES (gen_random_uuid(), CAST(:tenant_id AS uuid), :app_id, "
                    "CAST(:intent_id AS uuid), :receipt, :digest, :responded_at)"
                ),
                {
                    **self._scope(),
                    "intent_id": str(intent_id),
                    "receipt": provider_receipt_id,
                    "digest": response_digest,
                    "responded_at": responded_at,
                },
            )
            changed = session.execute(
                text(
                    "UPDATE platform.action_intent SET status = 'receipted', updated_at = now() "
                    "WHERE intent_id = CAST(:intent_id AS uuid) AND " + _SCOPE + " "
                    "AND status = 'intended' RETURNING CAST(mission_id AS text)"
                ),
                {**self._scope(), "intent_id": str(intent_id)},
            ).first()
            if changed is None:
                raise LookupError("intent is not in status intended")
            self._event(
                session,
                UUID(str(changed[0])),
                "action_receipted",
                {"intent_id": str(intent_id)},
                correlation_id,
            )

    def finish_intent(
        self,
        intent: IntentRecord,
        status: IntentStatus,
        event_type: str | None,
        payload: dict[str, object],
        correlation_id: str,
    ) -> None:
        allowed = _FINISH_FROM.get(status)
        if allowed is None:
            raise ValueError("unsupported final intent status")
        with self._tx() as session:
            changed = session.execute(
                text(
                    "UPDATE platform.action_intent SET status = :status, updated_at = now() "
                    "WHERE intent_id = CAST(:intent_id AS uuid) AND " + _SCOPE + " "
                    "AND status = ANY(:allowed) RETURNING 1"
                ),
                {
                    **self._scope(),
                    "intent_id": str(intent.intent_id),
                    "status": status.value,
                    "allowed": list(allowed),
                },
            ).first()
            if changed is None:
                raise LookupError("intent is not in a status that allows this change")
            if event_type is not None:
                self._event(session, intent.mission_id, event_type, payload, correlation_id)
            if status is IntentStatus.UNRESOLVED:
                self._audit(
                    session,
                    intent.mission_id,
                    AuditAction.ACTION_UNRESOLVED,
                    str(intent.intent_id),
                    correlation_id,
                    payload,
                )

    def record_denial(
        self, mission_id: UUID, tool_name: str, reason_code: str, correlation_id: str
    ) -> None:
        with self._tx() as session:
            self._event(
                session,
                mission_id,
                "tool_denied",
                {"tool_name": tool_name, "error_code": reason_code},
                correlation_id,
            )
            self._audit(
                session,
                mission_id,
                AuditAction.POLICY_DENIED,
                tool_name,
                correlation_id,
                {"reason_code": reason_code},
            )


def leased_action_store(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    dispatch: LeaseDispatch,
    *,
    redactor: Redactor | None = None,
    actor_subject: str = DEFAULT_ACTOR_SUBJECT,
    session_hook: Callable[[Session], None] | None = None,
) -> SqlActionStore:
    """Store whose every transaction is lease-fenced for the claimed dispatch.

    ``session_hook`` runs first in each transaction (tests use it for ``SET LOCAL ROLE``).
    """

    @contextmanager
    def opener() -> Iterator[Session]:
        with FencedTx(engine, tenant_id, app_id, dispatch).begin() as session:
            if session_hook is not None:
                session_hook(session)
            yield session

    return SqlActionStore(opener, tenant_id, app_id, redactor=redactor, actor_subject=actor_subject)
