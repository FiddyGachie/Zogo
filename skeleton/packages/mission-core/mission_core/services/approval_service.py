"""Approvals: request, decide, expire and consume (Requirement 12, transitions M4, M5, M6).

The service holds no SQL. Every state read and write goes through the ``ApprovalTx`` port, which
the caller binds to one tenant- and app-scoped transaction (see
``mission_core.repositories.approval_tx.SqlApprovalTx``). Rules for the outcome of a decision
live in the pure ``decide_rules``.

Contract notes:

* ``decide`` never raises for an expected refusal. It returns a ``DecisionResult`` whose ``code``
  the route maps to HTTP. The caller MUST commit the transaction in every case, because the
  ``approval_expired`` outcome has to persist the expiry and transition M6 (R12.9).
* The requester Identity_Key is stored on the approval (R29.1). ``allow_self_approval`` is taken
  from the Policy_Decision at request time and stored in the immutable ``action_summary``, so a
  later change of a rule cannot weaken an approval that already exists.
* ``consume`` and ``decide`` do not call the provider. ``consume`` refuses anything but an
  ``approved`` approval that is unexpired and whose Action_Hash matches (R12.13, R12.14).
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID, uuid4

from mission_core.domain.action_hash import ActionHashInput, action_hash
from mission_core.domain.identity import IdentityKey, same_identity
from mission_core.domain.models import (
    ApprovalStatus,
    MissionState,
    PolicyDecision,
    TaskStatus,
    Trigger,
)
from mission_core.domain.transitions import GuardInputs, transition

APPROVER_ROLES = frozenset({"admin", "owner"})
MAX_DESCRIPTION_CHARS = 500
EXPIRE_BATCH_LIMIT = 100

DecisionCode = Literal[
    "ok",
    "not_found",
    "forbidden",
    "self_approval_forbidden",
    "approval_not_pending",
    "approval_expired",
]


def decide_rules(
    current_status: str,
    requester: IdentityKey,
    approver: IdentityKey,
    allow_self_approval: bool,
) -> str:
    if current_status != "pending":
        return "invalid_status"
    if same_identity(requester, approver) and not allow_self_approval:
        return "self_approval_not_allowed"
    return "approved"


def approval_expiry(created_seconds: float, ttl_seconds: int) -> float:
    return created_seconds + ttl_seconds


class ApprovalRefusedError(Exception):
    """``consume`` refused: the approval does not authorise this action."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ApprovalRecord:
    approval_id: UUID
    tenant_id: UUID
    app_id: str
    mission_id: UUID
    task_id: UUID | None
    action_hash: str
    action_summary: dict[str, object]
    requester: IdentityKey
    approver: IdentityKey | None
    status: str
    rationale: str | None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None


@dataclass(frozen=True)
class ApprovalActor:
    """Server-derived caller. ``role`` comes from the membership lookup, never from the body."""

    identity: IdentityKey
    role: str
    actor_kind: Literal["user", "system"]
    correlation_id: str


@dataclass(frozen=True)
class MissionRef:
    mission_id: UUID
    tenant_id: UUID
    app_id: str
    actor: IdentityKey
    correlation_id: str


@dataclass(frozen=True)
class DecisionResult:
    code: DecisionCode
    approval: ApprovalRecord | None = None


class ApprovalTx(Protocol):
    """Everything the service needs, bound to one scoped transaction."""

    def insert_approval(self, record: ApprovalRecord) -> None: ...

    def get_approval(self, approval_id: UUID) -> ApprovalRecord | None:
        """Read one row in this tenant and app, locked ``FOR UPDATE``."""
        ...

    def mark_decided(
        self,
        approval_id: UUID,
        status: str,
        approver: IdentityKey | None,
        rationale: str | None,
        decided_at: datetime,
    ) -> bool:
        """Set ``status`` only while it is still ``pending``. False when no row changed."""
        ...

    def mark_consumed(self, approval_id: UUID) -> bool:
        """Set ``consumed`` only while ``approved``. False when no row changed."""
        ...

    def due_pending(self, now: datetime, limit: int) -> list[ApprovalRecord]:
        """Pending approvals with ``expires_at <= now``, locked with ``SKIP LOCKED``."""
        ...

    def count_pending(self, mission_id: UUID) -> int: ...

    def set_task_status(self, task_id: UUID, status: str) -> None: ...

    def mission_state(self, mission_id: UUID) -> MissionState: ...

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        """Conditional on ``expected``. Raises ``MissionVersionConflict`` when not applied."""
        ...

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: ApprovalActor
    ) -> None: ...

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ApprovalActor,
    ) -> None: ...


_NEVER = float("inf")


def _guards(now: datetime, *, pending: int = 0, status: str | None = None) -> GuardInputs:
    return GuardInputs(
        now=now.timestamp(), deadline_at=_NEVER, pending_approvals=pending, approval_status=status
    )


class ApprovalService:
    def request(
        self,
        tx: ApprovalTx,
        mission: MissionRef,
        task_id: UUID,
        decision: PolicyDecision,
        ah: ActionHashInput,
        description: str,
        now: datetime,
        actor: ApprovalActor,
    ) -> ApprovalRecord:
        """Insert a pending approval, set the task, apply M4 and audit (R12.1, R12.16).

        ``description`` must already be redacted (it comes from the Tool's ``describe_target``).
        Raises ``ValueError`` when the decision or the hash input does not match the mission.
        """
        if decision.decision != "require_approval" or decision.approval_ttl_seconds is None:
            raise ValueError("approval requires a require_approval decision with a TTL")
        if (ah.tenant_id, ah.app_id, ah.mission_id) != (
            str(mission.tenant_id),
            mission.app_id,
            str(mission.mission_id),
        ):
            raise ValueError("action hash input does not belong to the mission")
        summary: dict[str, object] = {
            "description": description[:MAX_DESCRIPTION_CHARS],
            "tool_name": ah.tool_name,
            "tool_version": ah.tool_version,
            "target_resource": ah.target_resource,
            "operation": ah.operation,
            "allow_self_approval": decision.allow_self_approval is True,
        }
        record = ApprovalRecord(
            approval_id=uuid4(),
            tenant_id=mission.tenant_id,
            app_id=mission.app_id,
            mission_id=mission.mission_id,
            task_id=task_id,
            action_hash=action_hash(ah),
            action_summary=summary,
            requester=mission.actor,
            approver=None,
            status=ApprovalStatus.PENDING.value,
            rationale=None,
            created_at=now,
            expires_at=now + timedelta(seconds=decision.approval_ttl_seconds),
        )
        tx.insert_approval(record)
        tx.set_task_status(task_id, TaskStatus.AWAITING_APPROVAL.value)
        state = tx.mission_state(mission.mission_id)
        if state is MissionState.RUNNING:  # a second pending approval keeps the state
            new = transition(state, Trigger.APPROVAL_REQUESTED, _guards(now, pending=1))
            tx.set_mission_state(mission.mission_id, state, new, "approval_requested")
        tx.append_event(
            mission.mission_id,
            "approval_requested",
            {"approval_id": str(record.approval_id), "expires_at": record.expires_at.isoformat()},
            actor,
        )
        tx.record_audit(
            mission.mission_id,
            "approval_requested",
            str(record.approval_id),
            {"action_hash": record.action_hash, "tool_name": ah.tool_name},
            actor,
        )
        return record

    def decide(
        self,
        tx: ApprovalTx,
        actor: ApprovalActor,
        approval_id: UUID,
        decision: Literal["approve", "deny"],
        rationale: str,
        now: datetime,
    ) -> DecisionResult:
        record = tx.get_approval(approval_id)
        if record is None:
            return DecisionResult("not_found")
        if actor.role not in APPROVER_ROLES:
            return DecisionResult("forbidden", record)
        allow_self = record.action_summary.get("allow_self_approval") is True
        outcome = decide_rules(record.status, record.requester, actor.identity, allow_self)
        if outcome == "invalid_status":
            return DecisionResult("approval_not_pending", record)
        if outcome == "self_approval_not_allowed":
            return DecisionResult("self_approval_forbidden", record)
        if now >= record.expires_at:
            expired = self._expire_one(tx, record, now, actor)
            code: DecisionCode = "approval_expired" if expired else "approval_not_pending"
            return DecisionResult(code, record)

        status = ApprovalStatus.APPROVED if decision == "approve" else ApprovalStatus.DENIED
        if not tx.mark_decided(approval_id, status.value, actor.identity, rationale, now):
            return DecisionResult("approval_not_pending", record)
        tx.append_event(
            record.mission_id,
            "approval_decided",
            {"approval_id": str(approval_id), "decision": status.value},
            actor,
        )
        tx.record_audit(
            record.mission_id,
            "approval_decided",
            str(approval_id),
            {"decision": status.value, "approver_issuer": actor.identity.issuer},
            actor,
        )
        if status is ApprovalStatus.APPROVED:
            self._apply_m5(tx, record, now)
        else:
            self._fail(tx, record, "approval_denied", ApprovalStatus.DENIED, now)
        return DecisionResult("ok", record)

    def expire_due(
        self, tx: ApprovalTx, now: datetime, actor: ApprovalActor
    ) -> list[ApprovalRecord]:
        """Expire every pending approval past ``expires_at`` (R12.10). Returns those expired."""
        expired: list[ApprovalRecord] = []
        for record in tx.due_pending(now, EXPIRE_BATCH_LIMIT):
            if self._expire_one(tx, record, now, actor):
                expired.append(record)
        return expired

    def consume(
        self,
        tx: ApprovalTx,
        approval_id: UUID,
        current_hash: str,
        now: datetime,
        actor: ApprovalActor,
    ) -> None:
        """Mark ``approved`` as ``consumed`` in the caller's intent transaction (R12.13/14).

        Raises ``ApprovalRefusedError``: ``not_found``, ``approval_not_authorising`` (any status
        but ``approved``, or expired) or ``action_hash_mismatch``. Nothing is changed on refusal.
        """
        record = tx.get_approval(approval_id)
        if record is None:
            raise ApprovalRefusedError("not_found")
        if record.status != ApprovalStatus.APPROVED.value or now >= record.expires_at:
            raise ApprovalRefusedError("approval_not_authorising")
        if not hmac.compare_digest(record.action_hash, current_hash):
            raise ApprovalRefusedError("action_hash_mismatch")
        if not tx.mark_consumed(approval_id):
            raise ApprovalRefusedError("approval_not_authorising")
        tx.append_event(
            record.mission_id, "approval_consumed", {"approval_id": str(approval_id)}, actor
        )
        tx.record_audit(
            record.mission_id,
            "approval_consumed",
            str(approval_id),
            {"action_hash": record.action_hash},
            actor,
        )

    def _expire_one(
        self, tx: ApprovalTx, record: ApprovalRecord, now: datetime, actor: ApprovalActor
    ) -> bool:
        if not tx.mark_decided(record.approval_id, ApprovalStatus.EXPIRED.value, None, None, now):
            return False
        tx.append_event(
            record.mission_id, "approval_expired", {"approval_id": str(record.approval_id)}, actor
        )
        tx.record_audit(
            record.mission_id,
            "approval_expired",
            str(record.approval_id),
            {"expires_at": record.expires_at.isoformat()},
            actor,
        )
        self._fail(tx, record, "approval_expired", ApprovalStatus.EXPIRED, now)
        return True

    def _apply_m5(self, tx: ApprovalTx, record: ApprovalRecord, now: datetime) -> None:
        pending = tx.count_pending(record.mission_id)
        state = tx.mission_state(record.mission_id)
        if pending == 0 and state is MissionState.AWAITING_APPROVAL:
            new = transition(state, Trigger.APPROVAL_DECIDED, _guards(now, status="approved"))
            tx.set_mission_state(record.mission_id, state, new, "approval_approved")

    def _fail(
        self,
        tx: ApprovalTx,
        record: ApprovalRecord,
        reason: str,
        status: ApprovalStatus,
        now: datetime,
    ) -> None:
        if record.task_id is not None:
            tx.set_task_status(record.task_id, TaskStatus.FAILED.value)
        state = tx.mission_state(record.mission_id)
        if state is MissionState.AWAITING_APPROVAL:  # M6 only from awaiting_approval
            new = transition(state, Trigger.APPROVAL_FAILED, _guards(now, status=status.value))
            tx.set_mission_state(record.mission_id, state, new, reason)
