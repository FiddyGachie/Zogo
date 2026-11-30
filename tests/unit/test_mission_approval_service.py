"""Unit tests for ApprovalService (task 7.6) against an in-memory ApprovalTx fake."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from mission_core.domain.action_hash import ActionHashInput, action_hash
from mission_core.domain.identity import IdentityKey, system_identity
from mission_core.domain.models import (
    MissionState,
    MissionVersionConflict,
    PolicyDecision,
)
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRecord,
    ApprovalRefusedError,
    ApprovalService,
    MissionRef,
)

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
TENANT = uuid4()
REQUESTER = IdentityKey("iss", "alice")
OTHER = IdentityKey("iss", "bob")


class FakeTx:
    def __init__(self) -> None:
        self.approvals: dict[UUID, ApprovalRecord] = {}
        self.task_status: dict[UUID, str] = {}
        self.states: dict[UUID, MissionState] = {}
        self.events: list[tuple[str, dict[str, object]]] = []
        self.audits: list[str] = []
        self.reasons: list[str] = []

    def insert_approval(self, record: ApprovalRecord) -> None:
        self.approvals[record.approval_id] = record

    def get_approval(self, approval_id: UUID) -> ApprovalRecord | None:
        return self.approvals.get(approval_id)

    def mark_decided(self, approval_id, status, approver, rationale, decided_at) -> bool:  # type: ignore[no-untyped-def]
        rec = self.approvals[approval_id]
        if rec.status != "pending":
            return False
        self.approvals[approval_id] = replace(
            rec, status=status, approver=approver, rationale=rationale, decided_at=decided_at
        )
        return True

    def mark_consumed(self, approval_id: UUID) -> bool:
        rec = self.approvals[approval_id]
        if rec.status != "approved":
            return False
        self.approvals[approval_id] = replace(rec, status="consumed")
        return True

    def due_pending(self, now: datetime, limit: int) -> list[ApprovalRecord]:
        return [r for r in self.approvals.values() if r.status == "pending" and r.expires_at <= now]

    def count_pending(self, mission_id: UUID) -> int:
        return sum(
            1
            for r in self.approvals.values()
            if r.mission_id == mission_id and r.status == "pending"
        )

    def set_task_status(self, task_id: UUID, status: str) -> None:
        self.task_status[task_id] = status

    def mission_state(self, mission_id: UUID) -> MissionState:
        return self.states[mission_id]

    def set_mission_state(self, mission_id, expected, new, reason) -> None:  # type: ignore[no-untyped-def]
        if self.states[mission_id] is not expected:
            raise MissionVersionConflict("changed")
        self.states[mission_id] = new
        self.reasons.append(reason)

    def append_event(self, mission_id, event_type, payload, actor) -> None:  # type: ignore[no-untyped-def]
        self.events.append((event_type, payload))

    def record_audit(self, mission_id, action, target_id, payload, actor) -> None:  # type: ignore[no-untyped-def]
        self.audits.append(action)


def _setup(
    ttl: int = 600, allow_self: bool = False, state: MissionState = MissionState.RUNNING
) -> tuple[FakeTx, ApprovalService, MissionRef, UUID, ApprovalHashHolder]:
    tx, mission_id, task_id = FakeTx(), uuid4(), uuid4()
    tx.states[mission_id] = state
    mission = MissionRef(mission_id, TENANT, "cloud", REQUESTER, "corr")
    ah = ActionHashInput(
        str(TENANT), "cloud", str(mission_id), "cloud_issue_create", "1", "repo/x", "create",
        {"title": "t"}, f"{mission_id}:{task_id}:0",
    )  # fmt: skip
    return tx, ApprovalService(), mission, task_id, ApprovalHashHolder(ah, ttl, allow_self)


class ApprovalHashHolder:
    def __init__(self, ah: ActionHashInput, ttl: int, allow_self: bool) -> None:
        self.ah = ah
        self.decision = PolicyDecision(
            decision="require_approval",
            reason_code="approval_required",
            policy_version=1,
            approval_ttl_seconds=ttl,
            allow_self_approval=allow_self,
        )


def _actor(identity: IdentityKey, role: str = "admin") -> ApprovalActor:
    return ApprovalActor(identity, role, "user", "corr")


def _request(
    tx: FakeTx, svc: ApprovalService, mission: MissionRef, task: UUID, h: ApprovalHashHolder
) -> ApprovalRecord:
    return svc.request(
        tx, mission, task, h.decision, h.ah, "Create issue", NOW, _actor(REQUESTER, "member")
    )


def test_request_sets_ttl_summary_task_m4_and_audit() -> None:
    tx, svc, mission, task, h = _setup(ttl=300)
    rec = _request(tx, svc, mission, task, h)
    assert rec.expires_at == NOW + timedelta(seconds=300)
    assert rec.status == "pending" and rec.requester == REQUESTER
    assert rec.action_hash == action_hash(h.ah)
    assert tx.task_status[task] == "awaiting_approval"
    assert tx.states[mission.mission_id] is MissionState.AWAITING_APPROVAL
    assert tx.audits == ["approval_requested"]
    assert "parameters" not in rec.action_summary
    assert len(str(rec.action_summary["description"])) <= 500


def test_request_truncates_description_and_rejects_foreign_hash_input() -> None:
    tx, svc, mission, task, h = _setup()
    rec = svc.request(tx, mission, task, h.decision, h.ah, "x" * 900, NOW, _actor(REQUESTER))
    assert len(str(rec.action_summary["description"])) == 500
    other = _setup()[4]
    with pytest.raises(ValueError):
        svc.request(tx, mission, task, h.decision, other.ah, "d", NOW, _actor(REQUESTER))
    allow = PolicyDecision(decision="allow", reason_code="x", policy_version=1)
    with pytest.raises(ValueError):
        svc.request(tx, mission, task, allow, h.ah, "d", NOW, _actor(REQUESTER))


def test_second_request_keeps_awaiting_state() -> None:
    tx, svc, mission, task, h = _setup()
    _request(tx, svc, mission, task, h)
    _request(tx, svc, mission, uuid4(), h)
    assert tx.states[mission.mission_id] is MissionState.AWAITING_APPROVAL
    assert tx.count_pending(mission.mission_id) == 2


def test_approve_applies_m5_and_leaves_hash_untouched() -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    res = svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", NOW)
    assert res.code == "ok"
    stored = tx.approvals[rec.approval_id]
    assert stored.status == "approved" and stored.approver == OTHER
    assert stored.action_hash == rec.action_hash
    assert tx.states[mission.mission_id] is MissionState.RUNNING


def test_approve_does_not_apply_m5_while_another_is_pending() -> None:
    tx, svc, mission, task, h = _setup()
    first = _request(tx, svc, mission, task, h)
    _request(tx, svc, mission, uuid4(), h)
    assert svc.decide(tx, _actor(OTHER), first.approval_id, "approve", "ok", NOW).code == "ok"
    assert tx.states[mission.mission_id] is MissionState.AWAITING_APPROVAL


def test_deny_fails_task_and_mission() -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    assert svc.decide(tx, _actor(OTHER), rec.approval_id, "deny", "no", NOW).code == "ok"
    assert tx.task_status[task] == "failed"
    assert tx.states[mission.mission_id] is MissionState.FAILED
    assert tx.reasons[-1] == "approval_denied"


@pytest.mark.parametrize("role", ["member", "viewer", "", "ADMIN"])
def test_non_approver_roles_are_forbidden_and_change_nothing(role: str) -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    res = svc.decide(tx, _actor(OTHER, role), rec.approval_id, "approve", "ok", NOW)
    assert res.code == "forbidden"
    assert tx.approvals[rec.approval_id].status == "pending"


def test_self_approval_blocked_by_identity_key_not_subject_alone() -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    same = svc.decide(tx, _actor(REQUESTER), rec.approval_id, "approve", "me", NOW)
    assert same.code == "self_approval_forbidden"
    assert tx.approvals[rec.approval_id].status == "pending"
    assert tx.states[mission.mission_id] is MissionState.AWAITING_APPROVAL
    same_subject_other_issuer = IdentityKey("other-iss", "alice")
    res = svc.decide(tx, _actor(same_subject_other_issuer), rec.approval_id, "approve", "x", NOW)
    assert res.code == "ok"


def test_self_approval_allowed_only_when_policy_decision_allowed_it() -> None:
    tx, svc, mission, task, h = _setup(allow_self=True)
    rec = _request(tx, svc, mission, task, h)
    assert svc.decide(tx, _actor(REQUESTER), rec.approval_id, "approve", "me", NOW).code == "ok"


def test_decide_unknown_id_is_not_found() -> None:
    tx, svc, *_ = _setup()
    assert svc.decide(tx, _actor(OTHER), uuid4(), "approve", "ok", NOW).code == "not_found"


@pytest.mark.parametrize("status", ["approved", "denied", "expired", "consumed", "withdrawn"])
def test_non_pending_status_is_refused(status: str) -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    tx.approvals[rec.approval_id] = replace(rec, status=status)
    res = svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", NOW)
    assert res.code == "approval_not_pending"
    assert tx.approvals[rec.approval_id].status == status


def test_decision_at_expiry_expires_and_applies_m6() -> None:
    tx, svc, mission, task, h = _setup(ttl=60)
    rec = _request(tx, svc, mission, task, h)
    res = svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", rec.expires_at)
    assert res.code == "approval_expired"
    assert tx.approvals[rec.approval_id].status == "expired"
    assert tx.task_status[task] == "failed"
    assert tx.states[mission.mission_id] is MissionState.FAILED
    assert tx.reasons[-1] == "approval_expired"
    assert "approval_expired" in tx.audits


def test_expire_due_expires_only_due_pending() -> None:
    tx, svc, mission, task, h = _setup(ttl=60)
    rec = _request(tx, svc, mission, task, h)
    sweeper = ApprovalActor(system_identity("w1"), "system", "system", "sweep")
    assert svc.expire_due(tx, NOW + timedelta(seconds=59), sweeper) == []
    done = svc.expire_due(tx, NOW + timedelta(seconds=60), sweeper)
    assert [r.approval_id for r in done] == [rec.approval_id]
    assert tx.states[mission.mission_id] is MissionState.FAILED
    assert svc.expire_due(tx, NOW + timedelta(hours=1), sweeper) == []


def test_expiry_on_terminal_mission_does_not_transition() -> None:
    tx, svc, mission, task, h = _setup(ttl=60)
    rec = _request(tx, svc, mission, task, h)
    tx.states[mission.mission_id] = MissionState.CANCELLED
    sweeper = ApprovalActor(system_identity("w1"), "system", "system", "sweep")
    assert len(svc.expire_due(tx, rec.expires_at, sweeper)) == 1
    assert tx.states[mission.mission_id] is MissionState.CANCELLED


def test_consume_marks_consumed_once_and_second_use_is_refused() -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", NOW)
    svc.consume(tx, rec.approval_id, rec.action_hash, NOW, _actor(OTHER))
    assert tx.approvals[rec.approval_id].status == "consumed"
    assert tx.audits[-1] == "approval_consumed"
    with pytest.raises(ApprovalRefusedError) as exc:
        svc.consume(tx, rec.approval_id, rec.action_hash, NOW, _actor(OTHER))
    assert exc.value.code == "approval_not_authorising"


def test_consume_refuses_hash_mismatch_without_changes() -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", NOW)
    changed = action_hash(replace(h.ah, parameters={"title": "other"}))
    with pytest.raises(ApprovalRefusedError) as exc:
        svc.consume(tx, rec.approval_id, changed, NOW, _actor(OTHER))
    assert exc.value.code == "action_hash_mismatch"
    assert tx.approvals[rec.approval_id].status == "approved"


@pytest.mark.parametrize("status", ["pending", "denied", "expired", "consumed", "withdrawn"])
def test_non_approved_statuses_never_authorise(status: str) -> None:
    tx, svc, mission, task, h = _setup()
    rec = _request(tx, svc, mission, task, h)
    tx.approvals[rec.approval_id] = replace(rec, status=status)
    with pytest.raises(ApprovalRefusedError) as exc:
        svc.consume(tx, rec.approval_id, rec.action_hash, NOW, _actor(OTHER))
    assert exc.value.code == "approval_not_authorising"


def test_consume_refuses_expired_approved_and_unknown() -> None:
    tx, svc, mission, task, h = _setup(ttl=60)
    rec = _request(tx, svc, mission, task, h)
    svc.decide(tx, _actor(OTHER), rec.approval_id, "approve", "ok", NOW)
    with pytest.raises(ApprovalRefusedError) as exc:
        svc.consume(tx, rec.approval_id, rec.action_hash, rec.expires_at, _actor(OTHER))
    assert exc.value.code == "approval_not_authorising"
    with pytest.raises(ApprovalRefusedError) as exc2:
        svc.consume(tx, uuid4(), rec.action_hash, NOW, _actor(OTHER))
    assert exc2.value.code == "not_found"
