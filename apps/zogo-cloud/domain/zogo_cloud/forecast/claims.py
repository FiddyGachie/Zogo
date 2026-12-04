"""Banned certainty claim guard."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GuardResult:
    text: str
    rejected: bool
    pattern_index: int | None


DEFAULT_PATTERNS = (
    r"(?:certainly|definitely)\s+(?:will|is)",
    r"(?:certainly|definitely).{0,40}(?:breach|attack|compromise|compromised|safe|secure)",
    r"guarantee(?:s|d)?",
    r"(?:no|zero)\s+risk",
    r"100\s*%\s*(?:secure|safe|protected)",
    r"inevitable",
)


def load_banned_claims(path: str | Path | None = None) -> tuple[re.Pattern[str], ...]:
    if path is not None:
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            patterns = tuple(re.compile(str(item), re.IGNORECASE) for item in raw)
            if patterns:
                return patterns
        except (OSError, json.JSONDecodeError, re.error):
            pass
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in DEFAULT_PATTERNS)


class ClaimsGuard:
    def __init__(self, patterns: tuple[re.Pattern[str], ...] | None = None) -> None:
        self.patterns = patterns or load_banned_claims()

    def first_match(self, text: str) -> int | None:
        for index, pattern in enumerate(self.patterns):
            if pattern.search(text):
                return index
        return None

    def guard(self, text: str, template: str) -> GuardResult:
        index = self.first_match(text)
        if index is not None:
            return GuardResult(template, True, index)
        return GuardResult(text, False, None)
