"""Small PEP 440 and semver ordering helpers."""

from __future__ import annotations

import re

try:
    from packaging.version import InvalidVersion, Version
except ImportError:  # pragma: no cover - dependency expected in workspace
    Version = None
    InvalidVersion = ValueError

_SEMVER = re.compile(
    r"^(?:v)?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


def pep440_parse(value: str) -> object | None:
    if Version is None:
        return None
    try:
        return Version(value)
    except InvalidVersion:
        return None


def semver_parse(value: str) -> tuple[int, int, int] | None:
    match = _SEMVER.match(value)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))
