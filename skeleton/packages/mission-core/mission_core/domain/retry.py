"""Pure retry decision helpers."""

from __future__ import annotations


def retry_decision(
    attempt_count: int,
    max_attempts: int,
    idempotent_safe: bool,
    provider_call_made: bool,
) -> bool:
    return idempotent_safe and not provider_call_made and attempt_count < max_attempts
