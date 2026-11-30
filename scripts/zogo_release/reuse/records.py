from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal


@dataclass(frozen=True)
class CoreChangeRecord:
    sha: str
    date: date
    reason: str
    category: Literal["initial", "unrelated_to_third_app", "required_by_third_app"]

    @classmethod
    def from_json(cls, value: object) -> "CoreChangeRecord":
        if not isinstance(value, dict):
            raise ValueError("core change record must be an object")
        sha = value.get("sha")
        date_text = value.get("date")
        reason = value.get("reason")
        category = value.get("category")
        if not isinstance(sha, str) or not isinstance(date_text, str):
            raise ValueError("core change record has invalid sha or date")
        if not isinstance(reason, str) or not 10 <= len(reason) <= 300:
            raise ValueError("core change record reason must be 10 to 300 characters")
        if category not in {"initial", "unrelated_to_third_app", "required_by_third_app"}:
            raise ValueError("invalid core change record category")
        return cls(
            sha=sha,
            date=date.fromisoformat(date_text),
            reason=reason,
            category=category,
        )
