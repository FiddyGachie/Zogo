"""Credential scope classification and retry helpers."""

from __future__ import annotations

import random
import re

CREDENTIAL_REF_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")


def classify_credential(
    scopes: tuple[str, ...] | list[str] | None,
    header_present: bool,
    attested: bool,
) -> dict[str, object]:
    if header_present:
        values = tuple(scopes or ())
        write_scopes = tuple(scope for scope in values if not scope.startswith("read:"))
        if not write_scopes:
            return {"result": "read_only_verified", "scopes": list(values)}
        return {"result": "credential_scope_write", "offending_scopes": list(write_scopes)}
    if attested:
        return {"result": "scope_undetectable_attested"}
    return {"result": "credential_scope_unverifiable"}


def backoff_wait(n: int, rng: random.Random | None = None) -> float:
    rng = rng or random
    maximum = min(8.0, 0.5 * (2 ** max(n - 1, 0)))
    return rng.uniform(0.0, maximum)
