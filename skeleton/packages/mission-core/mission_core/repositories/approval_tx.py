"""SQL binding of the ``ApprovalTx`` port. Every statement runs in the caller's scoped transaction.

The caller opens the transaction with ``scoped_transaction`` (tenant and app set with
``set_config(..., true)`` first, pooler compatible) and passes its ``Session`` here. Tenant and
app are also in every WHERE clause, so the filter does not rely on RLS alone.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState, MissionVersionConflict
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    ApprovalRepository,
    AuditEventStore,
    MissionEventStore,
)
from mission_core.services.approval_ports import ApprovalDecisionOutcome
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRecord,
    ApprovalService,
)


def _to_record(row: Row[tuple[object, ...]]) -> ApprovalRecord:
    summary = row.action_summary
    if isinstance(summary, str):
        summary = json.loads(summary)
    approver = (
        IdentityKey(row.approver_issuer, row.approver_subject)
        if row.approver_issuer is not None and row.approver_subject is not None
        else None
    )
    return ApprovalRecord(
        approval_id=row.approval_id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        mission_id=row.mission_id,
        task_id=row.task_id,
        action_hash=row.action_hash,
        action_summary=dict(summary),
        requester=IdentityKey(row.requester_issuer, row.requester_subject),
        approver=approver,
        status=row.status,
        rationale=row.rationale,
        created_at=row.created_at,
        expires_at=row.expires_at,
        decided_at=row.decided_at,
    )


class SqlApprovalTx(ApprovalRepository):
    def __init__(self, session: Session, tenant_id: UUID, app_id: str, redactor: Redactor) -> None:
        super().__init__(session, tenant_id, app_id)
        self._redactor = redactor
        self._events = MissionEventStore(session, tenant_id, app_id)
        self._audit = AuditEventStore(session, tenant_id, app_id)

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": self.tenant_id, "app_id": self.app_id}

    def insert_approval(self, record: ApprovalRecord) -> None:
        self.session.execute(
            text(
                "INSERT INTO platform.approval (approval_id, tenant_id, app_id, mission_id, "
                "task_id, action_hash, action_summary, requester_issuer, requester_subject, "
                "status, created_at, expires_at) VALUES (:approval_id, :tenant_id, :app_id, "
                ":mission_id, :task_id, :action_hash, CAST(:summary AS json), :issuer, "
                ":subject, 'pending', :created_at, :expires_at)"
            ),
            {
                **self._scope(),
                "approval_id": record.approval_id,
                "mission_id": record.mission_id,
                "task_id": record.task_id,
                "action_hash": record.action_hash,
                "summary": json.dumps(record.action_summary, sort_keys=True),
                "issuer": record.requester.issuer,
                "subject": record.requester.subject,
                "created_at": record.created_at,
                "expires_at": record.expires_at,
            },
        )

    def get_approval(self, approval_id: UUID) -> ApprovalRecord | None:
        row = self.session.execute(
            text(
                "SELECT approval_id, tenant_id, app_id, mission_id, task_id, action_hash, "
                "action_summary, requester_issuer, requester_subject, approver_issuer, "
                "approver_subject, status, rationale, created_at, expires_at, decided_at "
                "FROM platform.approval WHERE approval_id = :approval_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id FOR UPDATE"
            ),
            {**self._scope(), "approval_id": approval_id},
        ).first()
        return None if row is None else _to_record(row)

    def mark_decided(
        self,
        approval_id: UUID,
        status: str,
        approver: IdentityKey | None,
        rationale: str | None,
        decided_at: datetime,
    ) -> bool:
        result = self.session.execute(
            text(
                "UPDATE platform.approval SET status = :status, approver_issuer = :issuer, "
                "approver_subject = :subject, rationale = :rationale, decided_at = :decided_at "
                "WHERE approval_id = :approval_id AND tenant_id = :tenant_id "
                "AND app_id = :app_id AND status = 'pending'"
            ),
            {
                **self._scope(),
                "approval_id": approval_id,
                "status": status,
                "issuer": None if approver is None else approver.issuer,
                "subject": None if approver is None else approver.subject,
                "rationale": rationale,
                "decided_at": decided_at,
            },
        )
        return int(getattr(result, "rowcount", 0)) == 1

    def mark_consumed(self, approval_id: UUID) -> bool:
        result = self.session.execute(
            text(
                "UPDATE platform.approval SET status = 'consumed' WHERE approval_id = :approval_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id AND status = 'approved'"
            ),
            {**self._scope(), "approval_id": approval_id},
        )
        return int(getattr(result, "rowcount", 0)) == 1

    def due_pending(self, now: datetime, limit: int) -> list[ApprovalRecord]:
        rows = self.session.execute(
            text(
                "SELECT approval_id, tenant_id, app_id, mission_id, task_id, action_hash, "
                "action_summary, requester_issuer, requester_subject, approver_issuer, "
                "approver_subject, status, rationale, created_at, expires_at, decided_at "
                "FROM platform.approval WHERE tenant_id = :tenant_id "
                "AND app_id = :app_id AND status = 'pending' AND expires_at <= :now "
                "ORDER BY expires_at LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {**self._scope(), "now": now, "limit": limit},
        ).all()
        return [_to_record(row) for row in rows]

    def count_pending(self, mission_id: UUID) -> int:
        return int(
            self.session.execute(
                text(
                    "SELECT count(*) FROM platform.approval WHERE mission_id = :mission_id "
                    "AND tenant_id = :tenant_id AND app_id = :app_id AND status = 'pending'"
                ),
                {**self._scope(), "mission_id": mission_id},
            ).scalar_one()
        )

    def set_task_status(self, task_id: UUID, status: str) -> None:
        self.session.execute(
            text(
                "UPDATE platform.mission_task SET status = :status WHERE task_id = :task_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id"
            ),
            {**self._scope(), "task_id": task_id, "status": status},
        )

    def mission_state(self, mission_id: UUID) -> MissionState:
        value = self.session.execute(
            text(
                "SELECT state FROM platform.mission WHERE mission_id = :mission_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id FOR UPDATE"
            ),
            {**self._scope(), "mission_id": mission_id},
        ).scalar_one()
        return MissionState(value)

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        result = self.session.execute(
            text(
                "UPDATE platform.mission SET state = :new, state_reason = :reason, "
                "version = version + 1, updated_at = now() WHERE mission_id = :mission_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id AND state = :expected"
            ),
            {
                **self._scope(),
                "mission_id": mission_id,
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
        actor: ApprovalActor,
    ) -> None:
        self._events.append(
            mission_id,
            event_type,
            payload,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            actor.actor_kind,
            self._redactor,
        )

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ApprovalActor,
    ) -> None:
        self._audit.record(
            self.tenant_id,
            self.app_id,
            mission_id,
            action,
            target_id,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            actor.actor_kind,
            payload,
            self._redactor,
        )


class SqlApprovalDecider:
    """Route-facing adapter: one scoped transaction per decision, committed on every outcome.

    ``ApprovalService.decide`` returns refusals instead of raising, so the transaction commits
    and an ``approval_expired`` outcome persists the expiry and transition M6 (R12.9). Only an
    unexpected exception rolls back.
    """

    def __init__(
        self,
        engine: Engine,
        service: ApprovalService | None = None,
        *,
        redactor: Redactor | None = None,
        clock: Callable[[], datetime] | None = None,
        session_hook: Callable[[Session], None] | None = None,
    ) -> None:
        self._engine = engine
        self._service = service or ApprovalService()
        self._redactor = redactor or Redactor()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._session_hook = session_hook

    def decide(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ApprovalActor,
        approval_id: UUID,
        decision: Literal["approve", "deny"],
        rationale: str,
    ) -> ApprovalDecisionOutcome:
        now = self._clock()
        with scoped_transaction(self._engine, tenant_id, app_id) as session:
            if self._session_hook is not None:
                self._session_hook(session)
            tx = SqlApprovalTx(session, tenant_id, app_id, self._redactor)
            result = self._service.decide(tx, actor, approval_id, decision, rationale, now)
        return ApprovalDecisionOutcome(result, now)
