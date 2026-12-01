from __future__ import annotations

import difflib
from typing import Literal


def lockfile_change_ok(
    before: str,
    after: str,
    kind: Literal["pnpm", "uv"],
    app_slug: str,
    package: str,
) -> bool:
    before_lines = before.splitlines()
    after_lines = after.splitlines()
    for line in difflib.ndiff(before_lines, after_lines):
        if line.startswith("- "):
            return False

    if kind == "pnpm":
        for line in after_lines:
            if line.lstrip().startswith("apps/") and app_slug not in line:
                return False
        return True

    return all(
        app_slug in line or package in line or line.strip() in {"", "[[package]]"}
        for line in after_lines
    )
