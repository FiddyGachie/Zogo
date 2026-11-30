"""Deterministic simulator noise derived without Python's random module."""

from __future__ import annotations

import hashlib
from decimal import ROUND_HALF_EVEN, Decimal


def derive_noise(
    seed: int,
    sensor_ref: str,
    step_index: int,
    noise_bound: Decimal,
) -> Decimal:
    if noise_bound < 0:
        raise ValueError("noise_bound_must_be_nonnegative")
    digest = hashlib.sha256(f"{seed}:{sensor_ref}:{step_index}".encode()).hexdigest()
    fraction = Decimal(int(digest, 16)) / Decimal(2**256 - 1)
    noise = (fraction * 2 - 1) * noise_bound
    return noise.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
