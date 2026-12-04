"""Pure mission state transition table."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .models import InvalidTransitionError, MissionState, Trigger


@dataclass(frozen=True)
class GuardInputs:
    now: object
    deadline_at: object
    cancel_requested: bool = False
    tasks_persisted: bool = False
    plan_failures: int = 0
    plan_max_attempts: int = 2
    pending_approvals: int = 0
    approval_status: str | None = None
    all_tasks_finished: bool = False
    unresolved_intents: int = 0
    task_exhausted: bool = False
    budget_exceeded: bool = False
    policy_denied_at_execution: bool = False
    every_required_passed: bool = False
    any_required_failed: bool = False
    required_check_incomplete: bool = False
    reconcile_guard_ok: bool = False
    lease_expired: bool = False
    terminal_hook_failures: int = 0
    terminal_hook_max_attempts: int = 3


TransitionRow = tuple[MissionState, Trigger, MissionState, Callable[[GuardInputs], bool]]


def _order_value(value: object) -> float:
    timestamp = getattr(value, "timestamp", None)
    if callable(timestamp):
        return float(timestamp())
    return float(value)  # type: ignore[arg-type]


def _always(_: GuardInputs) -> bool:
    return True


def _m1(g: GuardInputs) -> bool:
    return not g.cancel_requested and _order_value(g.now) < _order_value(g.deadline_at)


def _m2(g: GuardInputs) -> bool:
    return g.tasks_persisted


def _m3(g: GuardInputs) -> bool:
    return g.plan_failures >= g.plan_max_attempts or _order_value(g.now) >= _order_value(
        g.deadline_at
    )


def _m4(g: GuardInputs) -> bool:
    return g.pending_approvals >= 1


def _m5(g: GuardInputs) -> bool:
    return g.approval_status == "approved" and g.pending_approvals == 0


def _m6(g: GuardInputs) -> bool:
    return g.approval_status in {"denied", "expired"} or _order_value(g.now) >= _order_value(
        g.deadline_at
    )


def _m7(g: GuardInputs) -> bool:
    return g.all_tasks_finished and g.unresolved_intents == 0


def _m8(g: GuardInputs) -> bool:
    failure = (
        g.task_exhausted
        or _order_value(g.now) >= _order_value(g.deadline_at)
        or g.budget_exceeded
        or g.policy_denied_at_execution
    )
    return failure and g.unresolved_intents == 0


def _m9(g: GuardInputs) -> bool:
    return g.unresolved_intents >= 1


def _m10(g: GuardInputs) -> bool:
    return g.every_required_passed


def _m11(g: GuardInputs) -> bool:
    return g.any_required_failed


def _m12(g: GuardInputs) -> bool:
    return not g.any_required_failed and g.required_check_incomplete


def _m13(g: GuardInputs) -> bool:
    return g.cancel_requested and g.unresolved_intents == 0


def _m18(g: GuardInputs) -> bool:
    return g.lease_expired and not g.tasks_persisted


def _m19(g: GuardInputs) -> bool:
    return _order_value(g.now) >= _order_value(g.deadline_at)


def _m20(g: GuardInputs) -> bool:
    return g.terminal_hook_failures >= g.terminal_hook_max_attempts


TRANSITION_TABLE: tuple[TransitionRow, ...] = (
    (MissionState.QUEUED, Trigger.CLAIM, MissionState.PLANNING, _m1),
    (MissionState.PLANNING, Trigger.PLAN_ACCEPTED, MissionState.RUNNING, _m2),
    (MissionState.PLANNING, Trigger.PLAN_REJECTED, MissionState.FAILED, _m3),
    (MissionState.RUNNING, Trigger.APPROVAL_REQUESTED, MissionState.AWAITING_APPROVAL, _m4),
    (MissionState.AWAITING_APPROVAL, Trigger.APPROVAL_DECIDED, MissionState.RUNNING, _m5),
    (MissionState.AWAITING_APPROVAL, Trigger.APPROVAL_FAILED, MissionState.FAILED, _m6),
    (MissionState.RUNNING, Trigger.TASKS_FINISHED, MissionState.VERIFYING, _m7),
    (MissionState.RUNNING, Trigger.EXECUTION_FAILED, MissionState.FAILED, _m8),
    (MissionState.RUNNING, Trigger.OUTCOME_UNKNOWN, MissionState.NEEDS_ATTENTION, _m9),
    (MissionState.VERIFYING, Trigger.VERIFICATION_DONE, MissionState.SUCCEEDED, _m10),
    (MissionState.VERIFYING, Trigger.VERIFICATION_DONE, MissionState.FAILED, _m11),
    (MissionState.VERIFYING, Trigger.VERIFICATION_DONE, MissionState.NEEDS_ATTENTION, _m12),
)


M13_STATES = (
    MissionState.QUEUED,
    MissionState.PLANNING,
    MissionState.RUNNING,
    MissionState.AWAITING_APPROVAL,
    MissionState.VERIFYING,
)

TRANSITION_TABLE = (
    TRANSITION_TABLE
    + tuple((state, Trigger.CANCEL_COMPLETE, MissionState.CANCELLED, _m13) for state in M13_STATES)
    + (
        (
            MissionState.NEEDS_ATTENTION,
            Trigger.RECONCILE_RESUME,
            MissionState.RUNNING,
            lambda g: g.reconcile_guard_ok,
        ),
        (
            MissionState.NEEDS_ATTENTION,
            Trigger.RECONCILE_CONFIRM_APPLIED,
            MissionState.VERIFYING,
            lambda g: g.reconcile_guard_ok,
        ),
        (
            MissionState.NEEDS_ATTENTION,
            Trigger.RECONCILE_MARK_FAILED,
            MissionState.FAILED,
            lambda g: g.reconcile_guard_ok,
        ),
        (
            MissionState.NEEDS_ATTENTION,
            Trigger.RECONCILE_CANCEL,
            MissionState.CANCELLED,
            lambda g: g.reconcile_guard_ok,
        ),
        (MissionState.PLANNING, Trigger.LEASE_EXPIRED, MissionState.QUEUED, _m18),
        (MissionState.QUEUED, Trigger.DEADLINE_PASSED, MissionState.FAILED, _m19),
    )
)

M20_STATES = (
    MissionState.QUEUED,
    MissionState.PLANNING,
    MissionState.RUNNING,
    MissionState.AWAITING_APPROVAL,
    MissionState.VERIFYING,
)

TRANSITION_TABLE = TRANSITION_TABLE + tuple(
    (state, Trigger.TERMINAL_HOOK_FAILED, MissionState.NEEDS_ATTENTION, _m20)
    for state in M20_STATES
)


def allowed_pairs() -> frozenset[tuple[MissionState, MissionState]]:
    return frozenset((row[0], row[2]) for row in TRANSITION_TABLE)


def transition(
    state: MissionState,
    trigger: Trigger,
    guard_inputs: GuardInputs,
) -> MissionState:
    for from_state, row_trigger, to_state, guard in TRANSITION_TABLE:
        if from_state == state and row_trigger == trigger:
            if guard(guard_inputs):
                return to_state
    raise InvalidTransitionError(f"Transition ({state.value}, {trigger.value}) is not allowed")
