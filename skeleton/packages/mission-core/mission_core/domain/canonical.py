"""Canonical JSON utilities for mission request and action hashes."""

from __future__ import annotations

import json
import math
from typing import Any

from .models import FloatInParametersError


def _reject_floats(value: object) -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise FloatInParametersError("NaN and infinity are not allowed")
        raise FloatInParametersError("floating-point parameters are not allowed")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise FloatInParametersError("JSON object keys must be strings")
            _reject_floats(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _reject_floats(child)


def canonical_json(value: Any) -> bytes:
    _reject_floats(value)
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
