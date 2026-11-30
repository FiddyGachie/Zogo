from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str | None = None
    line: int | None = None
    message: str = ""
