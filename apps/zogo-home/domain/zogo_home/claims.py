"""Prevent simulator narratives from implying real-world protection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

SIMULATION_BANNER: Final = (
    "SIMULATED: this household, these readings and any action are produced by a simulator. "
    "No physical device is operated."
)
DISCLAIMER_TEXT: Final = (
    "ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety "
    "systems, emergency services or human judgment."
)

BANNED_PATTERNS: Final[tuple[str, ...]] = (
    r"(really|physically|actually)\s+(closed|shut)",
    r"prevent(ed|s)?\s+(a\s+|the\s+)?(flood|fire|explosion|damage|injury)",
    r"keep(s|ing)?\s+(you|your\s+(family|home|household))\s+safe",
    r"protect(ed|s)?\s+(your|the)\s+(home|family|household)",
    r"guarantee(s|d)?",
    r"stopped\s+the\s+(leak|fire)",
    r"replac(e|es|ing)\s+(a\s+|your\s+)?(smoke|gas|fire|co)\s+(alarm|detector)",
    r"emergency services (have been|were|are being) (called|notified|contacted)",
    r"(no|zero)\s+risk",
    r"100\s?%",
    r"(fully|completely)\s+safe",
)
_COMPILED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in BANNED_PATTERNS)


@dataclass(frozen=True)
class GuardResult:
    text: str
    pattern_index: int | None
    explanation_unavailable: bool


def first_match(text: str) -> int | None:
    if text in {SIMULATION_BANNER, DISCLAIMER_TEXT}:
        return None
    return next((index for index, pattern in enumerate(_COMPILED) if pattern.search(text)), None)


def guard(text: str, template: str) -> GuardResult:
    matched = first_match(text)
    if matched is None:
        return GuardResult(text, None, False)
    return GuardResult(template, matched, True)
