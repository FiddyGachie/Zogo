"""Terminal hook registry and bounded failure handling."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from mission_core.domain.models import MissionState, TerminalHookError


@dataclass(frozen=True)
class TerminalContext:
    mission_id: str
    tenant_id: str
    app_id: str
    mission_type: str
    state: MissionState


@dataclass(frozen=True)
class VerificationSummary:
    passed: int
    failed: int
    skipped: int


class TerminalHook(Protocol):
    def __call__(
        self,
        context: TerminalContext,
        verification: VerificationSummary,
    ) -> None: ...


_HOOKS: dict[tuple[str, str], list[Callable[[TerminalContext, VerificationSummary], None]]] = {}


def register_terminal_hook(
    app_id: str,
    mission_type: str,
    hook: Callable[[TerminalContext, VerificationSummary], None],
    known_mission_types: frozenset[str] | None = None,
) -> None:
    if known_mission_types is not None and mission_type not in known_mission_types:
        raise ValueError("unknown_mission_type")
    _HOOKS.setdefault((app_id, mission_type), []).append(hook)


def hooks_for(
    app_id: str, mission_type: str
) -> tuple[Callable[[TerminalContext, VerificationSummary], None], ...]:
    return tuple(_HOOKS.get((app_id, mission_type), ()))


def run_terminal_hooks(
    context: TerminalContext,
    verification: VerificationSummary,
) -> None:
    for hook in hooks_for(context.app_id, context.mission_type):
        try:
            hook(context, verification)
        except Exception as exc:
            raise TerminalHookError(
                f"terminal hook failed for mission {context.mission_id}"
            ) from exc
