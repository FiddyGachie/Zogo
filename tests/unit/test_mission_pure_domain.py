"""Tests for mission transition, identity, and canonical hashing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from mission_core.domain.action_hash import ActionHashInput, action_hash, request_hash
from mission_core.domain.identity import IdentityKey, same_identity, system_identity
from mission_core.domain.models import (
    FloatInParametersError,
    InvalidTransitionError,
    MissionState,
    Trigger,
)
from mission_core.domain.transitions import (
    TRANSITION_TABLE,
    GuardInputs,
    allowed_pairs,
    transition,
)


def test_transition_table_and_no_self_transitions() -> None:
    assert len(allowed_pairs()) == 26
    assert all(source != target for source, target in allowed_pairs())
    for source, _, target, _ in TRANSITION_TABLE:
        assert source not in {
            MissionState.SUCCEEDED,
            MissionState.FAILED,
            MissionState.CANCELLED,
        }
        assert source != target


def test_m20_requires_hook_failure_limit() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    below = GuardInputs(
        now=now,
        deadline_at=now + timedelta(hours=1),
        terminal_hook_failures=2,
        terminal_hook_max_attempts=3,
    )
    reached = GuardInputs(
        now=now,
        deadline_at=now + timedelta(hours=1),
        terminal_hook_failures=3,
        terminal_hook_max_attempts=3,
    )
    with pytest.raises(InvalidTransitionError):
        transition(MissionState.RUNNING, Trigger.TERMINAL_HOOK_FAILED, below)
    assert (
        transition(MissionState.RUNNING, Trigger.TERMINAL_HOOK_FAILED, reached)
        == MissionState.NEEDS_ATTENTION
    )


def test_identity_key_requires_pair_match() -> None:
    a = IdentityKey("issuer-a", "alice")
    assert not same_identity(a, IdentityKey("issuer-b", "alice"))
    assert not same_identity(a, IdentityKey("issuer-a", "bob"))
    assert same_identity(a, IdentityKey("issuer-a", "alice"))
    assert system_identity("worker-1") == IdentityKey("zogo-system", "worker-1")


def test_request_and_action_hash_key_order() -> None:
    assert request_hash({"b": 2, "a": 1}) == request_hash({"a": 1, "b": 2})
    base = ActionHashInput(
        tenant_id="tenant",
        app_id="cloud",
        mission_id="mission",
        tool_name="cloud_issue_create",
        tool_version="1",
        target_resource="repo",
        operation="create",
        parameters={"b": 2, "a": "1"},
        idempotency_key="idem-key",
    )
    changed = ActionHashInput(**{**base.__dict__, "operation": "update"})
    assert action_hash(base) != action_hash(changed)
    assert action_hash(base) == action_hash(
        ActionHashInput(**{**base.__dict__, "parameters": {"a": "1", "b": 2}})
    )


@pytest.mark.parametrize("parameters", [{"x": 1.5}, {"x": float("nan")}, {"x": 1e3}])
def test_hash_rejects_floats(parameters: dict[str, object]) -> None:
    value = ActionHashInput(
        tenant_id="tenant",
        app_id="cloud",
        mission_id="mission",
        tool_name="cloud_issue_create",
        tool_version="1",
        target_resource="repo",
        operation="create",
        parameters=parameters,
        idempotency_key="idem-key",
    )
    with pytest.raises(FloatInParametersError):
        action_hash(value)
