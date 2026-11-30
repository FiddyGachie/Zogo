from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .junit import parse_junit


@dataclass(frozen=True)
class MergedCounts:
    tests: int
    failures: int
    skipped: int
    errors: int
    names: tuple[str, ...]


def merge_junit(paths: list[Path]) -> MergedCounts:
    if not paths:
        raise ValueError("no JUnit inputs")
    tests = 0
    failures = 0
    skipped = 0
    names: list[str] = []
    for path in paths:
        if not path.exists():
            raise ValueError(f"missing JUnit input: {path}")
        counts = parse_junit(path)
        tests += counts.executed
        failures += counts.failed
        skipped += counts.skipped
        names.extend(counts.names)
    return MergedCounts(tests, failures, skipped, 0, tuple(names))
