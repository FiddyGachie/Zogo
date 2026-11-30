"""Tests for the mission-engine domain model scaffold."""

from __future__ import annotations

import pytest
from mission_core.domain.models import (
    ActorKind,
    ApprovalStatus,
    IntentStatus,
    MissionState,
    Sensitivity,
    StateReason,
    TaskStatus,
    ToolRegistration,
)
from pydantic import ValidationError


def test_enum_values_match_mission_contracts() -> None:
    assert set(MissionState) >= {
        MissionState.QUEUED,
        MissionState.PLANNING,
        MissionState.RUNNING,
        MissionState.AWAITING_APPROVAL,
        MissionState.VERIFYING,
        MissionState.SUCCEEDED,
        MissionState.FAILED,
        MissionState.CANCELLED,
        MissionState.NEEDS_ATTENTION,
    }
    assert set(TaskStatus) == {
        TaskStatus.PENDING,
        TaskStatus.RUNNING,
        TaskStatus.AWAITING_APPROVAL,
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.SKIPPED,
        TaskStatus.CANCELLED,
        TaskStatus.NEEDS_ATTENTION,
    }
    assert set(ApprovalStatus)
    assert set(IntentStatus)
    assert set(ActorKind) == {ActorKind.USER, ActorKind.SYSTEM, ActorKind.AGENT_RUNTIME}
    assert StateReason.TERMINAL_HOOK_FAILED.value == "terminal_hook_failed"


def _registration(**changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "name": "cloud_issue_create",
        "version": "1",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "permissions": frozenset({"cloud.issue.write"}),
        "sensitivity": Sensitivity.WRITE,
        "idempotent_safe": False,
        "description": "Create an issue",
    }
    values.update(changes)
    return values


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"unknown": True}, "unknown"),
        ({"description": ""}, "description"),
        ({"description": "x" * 501}, "description"),
        ({"timeout_seconds": 0}, "timeout_seconds"),
        ({"timeout_seconds": 601}, "timeout_seconds"),
    ],
)
def test_tool_registration_rejects_invalid_or_unknown_fields(
    changes: dict[str, object],
    field: str,
) -> None:
    with pytest.raises(ValidationError) as caught:
        ToolRegistration.model_validate(_registration(**changes))
    assert field in str(caught.value)
