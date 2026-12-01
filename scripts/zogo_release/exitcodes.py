from __future__ import annotations

from collections.abc import Iterable
from enum import IntEnum


class Exit(IntEnum):
    OK = 0
    FAILED = 1
    USAGE = 2


def combine(codes: Iterable[Exit]) -> Exit:
    values = tuple(codes)
    if not values:
        return Exit.OK
    return Exit(max(values))
