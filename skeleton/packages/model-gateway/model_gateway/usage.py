"""Deterministic usage and cost accounting."""

from __future__ import annotations

from math import ceil


def estimate_tokens(text: str) -> int:
    return ceil(len(text.encode("utf-8")) / 3)


def cost_micro_usd(tokens_in: int, tokens_out: int, price_in: int, price_out: int) -> int:
    if tokens_in < 0 or tokens_out < 0 or price_in < 0 or price_out < 0:
        raise ValueError("usage values must be non-negative")
    numerator = tokens_in * price_in + tokens_out * price_out
    return (numerator + 999) // 1000
