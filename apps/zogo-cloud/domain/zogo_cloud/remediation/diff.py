"""Unified-diff construction and in-memory application."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ApplyResult:
    applied: bool
    text: str
    rejected: int


def build_unified_diff(path: str, original: str, updated: str) -> str:
    diff = difflib.unified_diff(
        original.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="\n",
    )
    return "".join(diff)


def apply_diff(original: str, diff: str) -> ApplyResult:
    lines = original.splitlines(keepends=True)
    hunks = re.findall(
        r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@\n((?:[^+\-\s@].*\n|[+-].*\n|[ ].*\n)*)",
        diff,
    )
    if not hunks:
        return ApplyResult(False, original, 1)
    result = list(lines)
    rejects = 0
    offset = 0
    for old_start, _old_count, _new_start, _new_count, body in hunks:
        start = int(old_start) - 1 + offset
        body_lines = body.splitlines()
        old_lines = [line[1:] for line in body_lines if line.startswith((" ", "-"))]
        new_lines = [line[1:] for line in body_lines if line.startswith((" ", "+"))]
        old_block = "".join(line if line.endswith("\n") else line + "\n" for line in old_lines)
        actual = "".join(result[start : start + len(old_lines)])
        if actual != old_block:
            rejects += 1
            continue
        result[start : start + len(old_lines)] = [
            line if line.endswith("\n") else line + "\n" for line in new_lines
        ]
        offset += len(new_lines) - len(old_lines)
    if rejects:
        return ApplyResult(False, "".join(result), rejects)
    return ApplyResult(True, "".join(result), 0)
