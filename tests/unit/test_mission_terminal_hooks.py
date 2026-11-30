"""Terminal hook registry and failure tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from mission_core.domain.models import MissionState, TerminalHookError
from mission_core.services.mission_service import MissionRecord, MissionService
from mission_core.services.terminal_hooks import (
    TerminalContext,
    VerificationSummary,
    register_terminal_hook,
    run_terminal_hooks,
)


def _context(app_id: str = "cloud") -> TerminalContext:
    return TerminalContext(
        mission_id=str(uuid4()),
        tenant_id=str(uuid4()),
        app_id=app_id,
        mission_type="reference_noop",
        state=MissionState.SUCCEEDED,
    )


def test_terminal_hook_success_and_order() -> None:
    calls: list[str] = []
    register_terminal_hook(
        "cloud",
        "reference_noop",
        lambda context, verification: calls.append("first"),
        known_mission_types=frozenset({"reference_noop"}),
    )
    register_terminal_hook(
        "cloud",
        "reference_noop",
        lambda context, verification: calls.append("second"),
    )
    run_terminal_hooks(_context(), VerificationSummary(passed=1, failed=0, skipped=0))
    assert calls[-2:] == ["first", "second"]


def test_terminal_hook_failure_is_typed() -> None:
    def fail(context: TerminalContext, verification: VerificationSummary) -> None:
        raise RuntimeError("hook failure")

    register_terminal_hook("cloud", "reference_noop", fail)
    with pytest.raises(TerminalHookError):
        run_terminal_hooks(_context(), VerificationSummary(passed=1, failed=0, skipped=0))


def test_persistent_terminal_hook_failure_moves_to_needs_attention() -> None:
    service = MissionService()
    mission = MissionRecord(uuid4(), MissionState.RUNNING, 1, "hash")
    mission = service.record_terminal_hook_failure(mission, max_attempts=3)
    mission = service.record_terminal_hook_failure(mission, max_attempts=3)
    mission = service.record_terminal_hook_failure(mission, max_attempts=3)
    assert mission.state == MissionState.NEEDS_ATTENTION
    assert mission.terminal_hook_failures == 3


def test_service_applies_the_configured_terminal_hook_limit() -> None:
    mission = MissionRecord(uuid4(), MissionState.RUNNING, 1, "hash")
    service = MissionService(terminal_hook_max_attempts=2)
    mission = service.record_terminal_hook_failure(mission)
    assert mission.state == MissionState.RUNNING
    mission = service.record_terminal_hook_failure(mission)
    assert mission.state == MissionState.NEEDS_ATTENTION  # M20 at the second failure, not the third
