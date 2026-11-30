"""Unresolved intents and reconciliation (R14, R26.9 to R26.11) with fakes. No database."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import IntentStatus, MissionState, Trigger
from mission_core.domain.reconcile import (
    ReconcileAction,
    UnresolvedEvent,
    is_open_intent,
    is_unresolved_intent,
    may_retry_automatically,
    retry_key,
    split_retry_key,
    state_digest,
    unresolved_handling,
)
from mission_core.domain.transitions import TRANSITION_TABLE
from mission_core.services.action_executor import FakeProvider, IntentRecord, idempotency_key
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_cancel import EvidenceFact, reconcile_guard
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileMission,
    ReconcileResult,
    ReconcileTx,
)
from mission_core.services.terminal_hooks import (
    TerminalContext,
    VerificationSummary,
    register_terminal_hook,
)

TENANT = uuid4()
ADMIN = IdentityKey("iss", "ada")
EXPECTED: dict[str, object] = {"running": True}
NOT_APPLIED: dict[str, object] = {"running": False}


# --------------------------------------------------------------------------- pure rules


@pytest.mark.parametrize(
    ("status", "receipt", "read", "expected"),
    [
        ("intended", False, False, True),
        ("intended", True, False, False),
        ("intended", False, True, False),
        ("receipted", False, False, False),
        ("unresolved", False, False, False),
        ("confirmed_applied", False, False, False),
        ("confirmed_not_applied", False, False, False),
    ],
)
def test_unresolved_intent_classification_is_iff(
    status: str, receipt: bool, read: bool, expected: bool
) -> None:
    assert is_unresolved_intent(status, receipt, read) is expected


@pytest.mark.parametrize("event", list(UnresolvedEvent))
def test_every_interruption_gives_unresolved_needs_attention_m9_and_no_more_calls(
    event: UnresolvedEvent,
) -> None:
    handling = unresolved_handling(event, "intended")
    assert handling is not None
    assert handling.intent_status is IntentStatus.UNRESOLVED
    assert handling.task_status.value == "needs_attention"
    assert handling.trigger is Trigger.OUTCOME_UNKNOWN
    assert handling.mission_state is MissionState.NEEDS_ATTENTION
    assert handling.state_reason == "unresolved_action"
    assert handling.further_provider_calls == 0
    row = next(r for r in TRANSITION_TABLE if r[1] is Trigger.OUTCOME_UNKNOWN)
    assert row[2] is handling.mission_state  # M9 targets needs_attention


def test_a_known_outcome_is_not_handled_as_unresolved() -> None:
    assert unresolved_handling(UnresolvedEvent.TIMEOUT, "intended", has_receipt=True) is None
    assert unresolved_handling(UnresolvedEvent.TIMEOUT, "receipted") is None


def test_open_intents_and_automatic_retry_rule() -> None:
    assert is_open_intent("intended") and is_open_intent("unresolved")
    assert not is_open_intent("confirmed_applied")
    assert may_retry_automatically(True, ("confirmed_not_applied",))
    assert may_retry_automatically(True, ())
    assert not may_retry_automatically(False, ())
    assert not may_retry_automatically(True, ("unresolved",))
    assert not may_retry_automatically(True, ("confirmed_not_applied", "confirmed_applied"))


def test_retry_key_suffix_round_trip() -> None:
    base = "m:t:0"
    assert retry_key(base, 0) == base
    assert retry_key(base, 2) == "m:t:0:r2"
    assert retry_key("m:t:0:r1", 3) == "m:t:0:r3"
    assert split_retry_key("m:t:0:r12") == ("m:t:0", 12)
    assert split_retry_key(base) == (base, 0)
    with pytest.raises(ValueError, match="negative"):
        retry_key(base, -1)


# --------------------------------------------------------------------------- guard


def _intent(status: str = "unresolved", key: str | None = None) -> IntentRecord:
    mission_id, task_id = uuid4(), uuid4()
    return IntentRecord(
        uuid4(),
        mission_id,
        task_id,
        key or idempotency_key(mission_id, task_id),
        "a" * 64,
        "service/api",
        "restart",
        status,
        None,
        dict(EXPECTED),
    )


def _fact(
    intent: IntentRecord, *, applied: bool, label: str = "observed", evidence_id: UUID | None = None
) -> EvidenceFact:
    observed = EXPECTED if applied else NOT_APPLIED
    return EvidenceFact(
        evidence_id or uuid4(),
        label,
        {"intent_id": str(intent.intent_id), "observed_sha256": state_digest(observed)},
    )


def _guard(
    action: ReconcileAction,
    *,
    role: str | None = "admin",
    state: str = "needs_attention",
    reason: str = "unresolved_action",
    tasks: int = 1,
    intents: Sequence[IntentRecord] = (),
    facts: Sequence[EvidenceFact] = (),
    ids: Sequence[UUID] | None = None,
) -> str:
    evidence_ids = [f.evidence_id for f in facts] if ids is None else list(ids)
    return reconcile_guard(action, evidence_ids, facts, state, reason, tasks, intents, role)


@pytest.mark.parametrize("role", ["member", "viewer", None])
@pytest.mark.parametrize("action", list(ReconcileAction))
def test_guard_forbids_non_admin_before_anything_else(
    role: str | None, action: ReconcileAction
) -> None:
    assert _guard(action, role=role, state="running") == "forbidden"


@pytest.mark.parametrize("state", [s.value for s in MissionState if s.value != "needs_attention"])
@pytest.mark.parametrize("action", list(ReconcileAction))
def test_guard_requires_needs_attention(state: str, action: ReconcileAction) -> None:
    assert _guard(action, state=state) == "mission_not_in_needs_attention"


def test_guard_resume_needs_observed_evidence_that_the_action_did_not_apply() -> None:
    intent = _intent()
    assert _guard(ReconcileAction.RESUME, intents=[intent]) == "reconciliation_evidence_required"
    good = _fact(intent, applied=False)
    assert _guard(ReconcileAction.RESUME, intents=[intent], facts=[good]) == "ok"
    shows_applied = _fact(intent, applied=True)
    assert (
        _guard(ReconcileAction.RESUME, intents=[intent], facts=[shows_applied])
        == "reconciliation_evidence_required"
    )


def test_guard_confirm_applied_needs_observed_evidence_that_it_applied() -> None:
    intent = _intent()
    assert (
        _guard(
            ReconcileAction.CONFIRM_APPLIED, intents=[intent], facts=[_fact(intent, applied=True)]
        )
        == "ok"
    )
    assert (
        _guard(
            ReconcileAction.CONFIRM_APPLIED, intents=[intent], facts=[_fact(intent, applied=False)]
        )
        == "reconciliation_evidence_required"
    )


@pytest.mark.parametrize("label", ["reported", "inferred", "assumed", "disputed"])
def test_guard_refuses_evidence_that_is_not_observed(label: str) -> None:
    intent = _intent()
    fact = _fact(intent, applied=False, label=label)
    assert (
        _guard(ReconcileAction.RESUME, intents=[intent], facts=[fact])
        == "reconciliation_evidence_required"
    )


def test_guard_refuses_missing_foreign_or_unlinked_evidence() -> None:
    intent, other = _intent(), _intent()
    good = _fact(intent, applied=False)
    unknown = uuid4()  # not returned by the tenant, app and mission scoped lookup
    assert (
        _guard(
            ReconcileAction.RESUME, intents=[intent], facts=[good], ids=[good.evidence_id, unknown]
        )
        == "reconciliation_evidence_required"
    )
    assert (
        _guard(ReconcileAction.RESUME, intents=[intent], facts=[_fact(other, applied=False)])
        == "reconciliation_evidence_required"
    )
    no_digest = EvidenceFact(uuid4(), "observed", {"intent_id": str(intent.intent_id)})
    assert (
        _guard(ReconcileAction.RESUME, intents=[intent], facts=[no_digest])
        == "reconciliation_evidence_required"
    )


def test_guard_every_open_intent_needs_its_own_evidence() -> None:
    first, second = _intent(), _intent()
    only_first = [_fact(first, applied=False)]
    assert (
        _guard(ReconcileAction.RESUME, intents=[first, second], facts=only_first)
        == "reconciliation_evidence_required"
    )
    both = [*only_first, _fact(second, applied=False)]
    assert _guard(ReconcileAction.RESUME, intents=[first, second], facts=both) == "ok"


def test_guard_resume_or_confirm_without_an_open_intent_is_not_applicable() -> None:
    assert _guard(ReconcileAction.RESUME) == "reconcile_action_not_applicable"
    assert _guard(ReconcileAction.CONFIRM_APPLIED) == "reconcile_action_not_applicable"


@pytest.mark.parametrize("action", [ReconcileAction.MARK_FAILED, ReconcileAction.CANCEL])
def test_guard_mark_failed_and_cancel_need_no_evidence(action: ReconcileAction) -> None:
    assert _guard(action, intents=[_intent()]) == "ok"
    assert _guard(action, reason="terminal_hook_failed", tasks=0) == "ok"


def test_guard_terminal_hook_failed_rules_r14_13() -> None:
    hook = "terminal_hook_failed"
    assert _guard(ReconcileAction.RESUME, reason=hook) == "ok"  # zero evidence, no intent
    assert _guard(ReconcileAction.RESUME, reason=hook, tasks=0) == "reconcile_action_not_applicable"
    assert _guard(ReconcileAction.CONFIRM_APPLIED, reason=hook) == "reconcile_action_not_applicable"


# --------------------------------------------------------------------------- service with a fake tx


@dataclass
class World:
    mission: ReconcileMission
    role: str | None = "admin"
    intents: dict[UUID, IntentRecord] = field(default_factory=dict)
    tasks: dict[UUID, str] = field(default_factory=dict)
    retries: dict[UUID, int] = field(default_factory=dict)
    evidence: dict[UUID, EvidenceFact] = field(default_factory=dict)
    approvals_withdrawn: int = 0
    hook_failures: int = 0
    events: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    audits: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    opened: int = 0


class FakeTx:
    def __init__(self, world: World) -> None:
        self.w = world

    def load_mission(self, mission_id: UUID) -> ReconcileMission | None:
        return self.w.mission if mission_id == self.w.mission.mission_id else None

    def membership_role(self, issuer: str, subject: str) -> str | None:
        assert (issuer, subject) == (ADMIN.issuer, ADMIN.subject)
        return self.w.role

    def open_intents(self, mission_id: UUID) -> list[IntentRecord]:
        return [i for i in self.w.intents.values() if i.status in {"intended", "unresolved"}]

    def evidence(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> list[EvidenceFact]:
        return [self.w.evidence[i] for i in evidence_ids if i in self.w.evidence]

    def finish_intent(self, intent_id: UUID, status: IntentStatus) -> bool:
        current = self.w.intents[intent_id]
        if current.status not in {"intended", "unresolved"}:
            return False
        self.w.intents[intent_id] = replace(current, status=status.value)
        return True

    def set_task_status(self, task_id: UUID, status: str) -> None:
        self.w.tasks[task_id] = status

    def set_task_retry(self, task_id: UUID, retry: int) -> None:
        self.w.retries[task_id] = retry

    def cancel_open_tasks(self, mission_id: UUID) -> int:
        n = 0
        for task_id, status in self.w.tasks.items():
            if status in {"pending", "awaiting_approval", "needs_attention"}:
                self.w.tasks[task_id] = "cancelled"
                n += 1
        return n

    def withdraw_pending_approvals(self, mission_id: UUID) -> int:
        self.w.approvals_withdrawn += 1
        return 1

    def reset_terminal_hook_failures(self, mission_id: UUID) -> None:
        self.w.hook_failures = 0

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        assert self.w.mission.state is expected
        self.w.mission = replace(self.w.mission, state=new, state_reason=reason)

    def stored_state(self, mission_id: UUID) -> MissionState:
        return self.w.mission.state

    def verification_summary(self, mission_id: UUID) -> VerificationSummary:
        return VerificationSummary(0, 0, 0)

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: ReconcileActor
    ) -> None:
        self.w.events.append((event_type, payload))

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None:
        self.w.audits.append((action, payload))

    def record_terminal_hook_failure(
        self, mission_id: UUID, hook_name: str, actor: ReconcileActor
    ) -> None:
        self.w.hook_failures += 1
        self.w.events.append(("terminal_hook_failed", {"hook": hook_name}))
        self.w.audits.append(("terminal_hook_failed", {"hook": hook_name}))


def _opener(world: World):  # type: ignore[no-untyped-def]
    @contextmanager
    def open_tx() -> Iterator[ReconcileTx]:
        snapshot = copy.deepcopy(world.__dict__)
        world.opened += 1
        try:
            yield FakeTx(world)
        except BaseException:
            opened = world.opened
            world.__dict__.update(snapshot)  # rollback
            world.opened = opened
            raise

    return open_tx


def _world(
    *, reason: str = "unresolved_action", app_id: str | None = None, with_intent: bool = True
) -> tuple[World, IntentRecord | None, UUID]:
    mission_id, task_id = uuid4(), uuid4()
    mission = ReconcileMission(
        mission_id,
        TENANT,
        app_id or f"app-{uuid4().hex[:8]}",
        "reference_noop",
        MissionState.NEEDS_ATTENTION,
        reason,
        1,
    )
    world = World(mission)
    world.tasks[task_id] = "needs_attention"
    intent: IntentRecord | None = None
    if with_intent:
        intent = IntentRecord(
            uuid4(),
            mission_id,
            task_id,
            idempotency_key(mission_id, task_id),
            "b" * 64,
            "service/api",
            "restart",
            "unresolved",
            None,
            dict(EXPECTED),
        )
        world.intents[intent.intent_id] = intent
    return world, intent, task_id


def _evidence(world: World, intent: IntentRecord, *, applied: bool) -> UUID:
    fact = _fact(intent, applied=applied)
    world.evidence[fact.evidence_id] = fact
    return fact.evidence_id


ACTOR = ReconcileActor(ADMIN, "corr-1")


def _run(
    world: World, action: ReconcileAction, evidence: Sequence[UUID] = (), why: str = "checked"
) -> ReconcileResult:
    cmd = ReconcileCommand(action, why, tuple(evidence))
    return MissionService().reconcile(_opener(world), ACTOR, world.mission.mission_id, cmd)


def test_resume_marks_intent_not_applied_resets_task_and_issues_r1_key() -> None:
    world, intent, task_id = _world()
    assert intent is not None
    result = _run(world, ReconcileAction.RESUME, [_evidence(world, intent, applied=False)])
    assert result.state is MissionState.RUNNING  # M14
    assert world.mission.state_reason == "none"
    assert world.intents[intent.intent_id].status == "confirmed_not_applied"
    assert world.tasks[task_id] == "pending"
    assert world.retries[task_id] == 1
    assert result.retry_keys == (f"{intent.idempotency_key}:r1",)


def test_second_resume_uses_the_next_suffix() -> None:
    world, intent, task_id = _world()
    assert intent is not None
    key = f"{intent.idempotency_key}:r1"
    world.intents[intent.intent_id] = replace(intent, idempotency_key=key)
    result = _run(
        world,
        ReconcileAction.RESUME,
        [_evidence(world, world.intents[intent.intent_id], applied=False)],
    )
    assert world.retries[task_id] == 2
    assert result.retry_keys == (f"{intent.idempotency_key}:r2",)


def test_confirm_applied_sets_intent_applied_and_task_succeeded_m15() -> None:
    world, intent, task_id = _world()
    assert intent is not None
    result = _run(world, ReconcileAction.CONFIRM_APPLIED, [_evidence(world, intent, applied=True)])
    assert result.state is MissionState.VERIFYING
    assert world.intents[intent.intent_id].status == "confirmed_applied"
    assert world.tasks[task_id] == "succeeded"


def test_mark_failed_keeps_intent_unresolved_and_fails_task_m16() -> None:
    world, intent, task_id = _world()
    assert intent is not None
    result = _run(world, ReconcileAction.MARK_FAILED)
    assert result.state is MissionState.FAILED
    assert world.mission.state_reason == "reconciled_failed"
    assert world.intents[intent.intent_id].status == "unresolved"
    assert world.tasks[task_id] == "failed"


def test_cancel_cancels_tasks_withdraws_approvals_m17() -> None:
    world, _, task_id = _world()
    result = _run(world, ReconcileAction.CANCEL)
    assert result.state is MissionState.CANCELLED
    assert world.mission.state_reason == "reconciled_cancelled"
    assert world.tasks[task_id] == "cancelled"
    assert world.approvals_withdrawn == 1


def test_reconciled_event_and_audit_carry_the_required_fields() -> None:
    world, intent, _ = _world()
    assert intent is not None
    ev = _evidence(world, intent, applied=False)
    _run(world, ReconcileAction.RESUME, [ev], "read the service state myself")
    reconciled = [p for t, p in world.events if t == "reconciled"]
    audit = [p for a, p in world.audits if a == "reconciled"]
    assert len(reconciled) == 1 and len(audit) == 1
    for payload in (reconciled[0], audit[0]):
        assert payload["approver_subject"] == "ada"
        assert payload["action"] == "resume"
        assert payload["rationale"] == "read the service state myself"
        assert payload["intent_ids"] == [str(intent.intent_id)]
        assert payload["evidence_ids"] == [str(ev)]
    assert any(t == "state_transition" for t, _ in world.events)


@pytest.mark.parametrize("role", ["member", "viewer", None])
def test_non_admin_is_forbidden_by_membership_not_by_request(role: str | None) -> None:
    world, _, _ = _world()
    world.role = role
    with pytest.raises(ReconcileError) as err:
        _run(world, ReconcileAction.CANCEL)
    assert err.value.code == "forbidden"
    assert world.mission.state is MissionState.NEEDS_ATTENTION
    assert world.events == []


def test_unknown_mission_is_not_found_and_other_state_is_conflict() -> None:
    world, _, _ = _world()
    with pytest.raises(ReconcileError) as err:
        MissionService().reconcile(
            _opener(world), ACTOR, uuid4(), ReconcileCommand(ReconcileAction.CANCEL, "x")
        )
    assert err.value.code == "not_found"
    world.mission = replace(world.mission, state=MissionState.RUNNING)
    with pytest.raises(ReconcileError) as err2:
        _run(world, ReconcileAction.CANCEL)
    assert err2.value.code == "mission_not_in_needs_attention"


def test_refused_evidence_changes_nothing() -> None:
    world, intent, task_id = _world()
    assert intent is not None
    with pytest.raises(ReconcileError) as err:
        _run(world, ReconcileAction.RESUME, [])
    assert err.value.code == "reconciliation_evidence_required"
    wrong = _evidence(world, intent, applied=True)  # shows it applied: cannot justify a resume
    with pytest.raises(ReconcileError):
        _run(world, ReconcileAction.RESUME, [wrong])
    assert world.intents[intent.intent_id].status == "unresolved"
    assert world.tasks[task_id] == "needs_attention"
    assert world.events == [] and world.retries == {}


@pytest.mark.parametrize("rationale", ["", "x" * 1001])
def test_rationale_length_is_enforced(rationale: str) -> None:
    world, _, _ = _world()
    with pytest.raises(ReconcileError) as err:
        _run(world, ReconcileAction.CANCEL, why=rationale)
    assert err.value.code == "validation_error"


def test_terminal_hook_failed_resume_needs_no_evidence_and_changes_no_intent_or_task() -> None:
    world, intent, task_id = _world(reason="terminal_hook_failed", with_intent=False)
    world.hook_failures = 3
    result = _run(world, ReconcileAction.RESUME)
    assert result.state is MissionState.RUNNING
    assert world.hook_failures == 0
    assert world.tasks[task_id] == "needs_attention"
    assert world.retries == {} and world.intents == {}
    assert intent is None


def test_terminal_hook_failed_refuses_confirm_applied_and_resume_with_zero_tasks() -> None:
    world, _, _ = _world(reason="terminal_hook_failed", with_intent=False)
    with pytest.raises(ReconcileError) as err:
        _run(world, ReconcileAction.CONFIRM_APPLIED)
    assert err.value.code == "reconcile_action_not_applicable"
    world.mission = replace(world.mission, task_count=0)
    with pytest.raises(ReconcileError) as err2:
        _run(world, ReconcileAction.RESUME)
    assert err2.value.code == "reconcile_action_not_applicable"


@pytest.mark.parametrize(
    ("action", "state"),
    [
        (ReconcileAction.MARK_FAILED, MissionState.FAILED),
        (ReconcileAction.CANCEL, MissionState.CANCELLED),
    ],
)
def test_terminal_hook_failed_mark_failed_and_cancel_work_as_usual(
    action: ReconcileAction, state: MissionState
) -> None:
    world, _, _ = _world(reason="terminal_hook_failed", with_intent=False)
    assert _run(world, action).state is state


def test_terminal_hooks_run_for_m16_and_m17_in_the_same_transaction() -> None:
    world, _, _ = _world()
    seen: list[tuple[str, MissionState]] = []

    def hook(context: TerminalContext, verification: VerificationSummary) -> None:
        seen.append((context.mission_id, context.state))

    register_terminal_hook(world.mission.app_id, "reference_noop", hook)
    _run(world, ReconcileAction.CANCEL)
    assert seen == [(str(world.mission.mission_id), MissionState.CANCELLED)]
    world2, _, _ = _world(app_id=world.mission.app_id)
    _run(world2, ReconcileAction.MARK_FAILED)
    assert seen[-1] == (str(world2.mission.mission_id), MissionState.FAILED)


def test_hook_not_run_for_m14_and_m15() -> None:
    world, intent, _ = _world()
    assert intent is not None
    seen: list[str] = []
    register_terminal_hook(
        world.mission.app_id, "reference_noop", lambda c, v: seen.append("called")
    )
    _run(world, ReconcileAction.RESUME, [_evidence(world, intent, applied=False)])
    assert seen == []


def test_hook_failure_rolls_back_stays_needs_attention_counts_and_is_internal_error() -> None:
    world, _, task_id = _world()

    def broken(context: TerminalContext, verification: VerificationSummary) -> None:
        raise RuntimeError("secret detail must not leak")

    register_terminal_hook(world.mission.app_id, "reference_noop", broken)
    with pytest.raises(ReconcileError) as err:
        _run(world, ReconcileAction.CANCEL)
    assert err.value.code == "internal_error"
    assert world.mission.state is MissionState.NEEDS_ATTENTION  # M17 rolled back, no M20
    assert world.tasks[task_id] == "needs_attention"
    assert world.hook_failures == 1  # recorded in a second transaction
    assert world.opened == 2
    failed = [p for t, p in world.events if t == "terminal_hook_failed"]
    assert failed == [{"hook": "broken"}]
    assert not any(t == "reconciled" for t, _ in world.events)


def test_nothing_in_the_worker_or_housekeeping_leaves_needs_attention() -> None:
    leaving = {row[1] for row in TRANSITION_TABLE if row[0] is MissionState.NEEDS_ATTENTION}
    assert leaving == {
        Trigger.RECONCILE_RESUME,
        Trigger.RECONCILE_CONFIRM_APPLIED,
        Trigger.RECONCILE_MARK_FAILED,
        Trigger.RECONCILE_CANCEL,
    }


# --------------------------------------------------------------------------- executor call count


def test_call_count_stays_one_after_lease_expiry_then_new_key_after_resume() -> None:
    from test_mission_action_executor import Rig  # type: ignore[import-not-found]  # noqa: PLC0415

    rig = Rig(provider=FakeProvider(fail_with="timeout"))
    assert rig.run().status == "unresolved"
    assert len(rig.provider.calls) == 1
    # lease expiry: the runner resumes; the executor must not call again for the key
    again = asyncio.run(rig.executor.resume(rig.scope, rig.task))
    assert again.status == "unresolved"
    assert len(rig.provider.calls) == 1
    assert unresolved_handling(UnresolvedEvent.LEASE_EXPIRED, "intended") is not None

    # reconcile resume: new key :r1, exactly one more call, and the old key is never reused
    rig.provider.fail_with = None
    retried = asyncio.run(rig.executor.execute(rig.scope, replace(rig.task, retry=1)))
    assert retried.status == "completed"
    assert rig.provider.keys == [rig.key, f"{rig.key}:r1"]
