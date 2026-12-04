"""Retry schedule and ``Retry-After`` handling (Requirements 3.12, 24.10).

Pure and deterministic: the random source is injected and nothing here sleeps or reads a clock
that the caller does not pass in.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime

from zogo_cloud.providers.credential import backoff_wait

MAX_RETRIES = 2
MAX_RETRY_AFTER_SECONDS = 30.0
RETRYABLE_METHODS = frozenset({"GET"})

__all__ = [
    "MAX_RETRIES",
    "MAX_RETRY_AFTER_SECONDS",
    "RETRYABLE_METHODS",
    "RetryDecision",
    "backoff_wait",
    "parse_retry_after",
    "plan_retry",
]


@dataclass(frozen=True)
class RetryDecision:
    """``retry`` is False when the caller must fail now; ``wait_seconds`` applies only if True."""

    retry: bool
    wait_seconds: float = 0.0


def parse_retry_after(value: str | None, now_epoch: float) -> float | None:
    """Parse delta-seconds or an HTTP date into non-negative seconds; ``None`` if absent/invalid."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.isascii() and text.isdigit():
        return float(int(text))
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, moment.timestamp() - now_epoch)


def plan_retry(
    *,
    method: str,
    retries_done: int,
    retryable: bool,
    retry_after: float | None,
    remaining_deadline: float,
    rng: random.Random | None = None,
) -> RetryDecision:
    """Decide whether another attempt is allowed and how long to wait before it.

    Only ``GET`` is retried, at most ``MAX_RETRIES`` times. The wait before retry ``n`` is the
    jittered backoff, raised to ``Retry-After`` when that is at most 30 s. A ``Retry-After`` above
    30 s, or a wait that would use up the operation deadline, ends the retries.
    """
    if method not in RETRYABLE_METHODS or not retryable or retries_done >= MAX_RETRIES:
        return RetryDecision(False)
    wait = backoff_wait(retries_done + 1, rng)
    if retry_after is not None:
        if retry_after > MAX_RETRY_AFTER_SECONDS:
            return RetryDecision(False)
        wait = max(wait, retry_after)
    if wait >= remaining_deadline:
        return RetryDecision(False)
    return RetryDecision(True, wait)
