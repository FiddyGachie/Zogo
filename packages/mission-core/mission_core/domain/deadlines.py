"""Pure mission deadline mapping."""

from __future__ import annotations


def deadline_decision(
    now_passed: bool,
    unresolved_intents: int,
    cancel_requested: bool,
) -> str:
    if unresolved_intents > 0:
        return "M9"
    if cancel_requested:
        return "M13"
    if now_passed:
        return "M19"
    return "M7"
