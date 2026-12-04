"""Rate_Limit_State: header parsing and the wait-or-fail decision (Requirement 24.11).

The state holds no credential value and no tenant identifier. It is keyed by provider, provider
instance and the Credential_Ref *name*, in a bounded least-recently-used mapping.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal

MAX_WAIT_SECONDS = 30.0
MAX_KEYS = 256
_EPOCH_THRESHOLD = 1_000_000_000

RateLimitKey = tuple[str, str | None, str]
"""(provider_id, provider_instance, credential_ref name)."""


@dataclass(frozen=True)
class RateLimitState:
    limit: int | None
    remaining: int | None
    reset_at: float | None  # epoch seconds

    @property
    def known(self) -> bool:
        return self.limit is not None or self.remaining is not None or self.reset_at is not None


@dataclass(frozen=True)
class RateLimitDecision:
    action: Literal["proceed", "wait", "fail"]
    wait_seconds: float = 0.0


def _int(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip()
    if not (text.isascii() and text.isdigit()):
        return None
    return int(text)


def _reset_epoch(headers: Mapping[str, str], now_epoch: float) -> float | None:
    reset = _int(headers.get("x-ratelimit-reset"))
    if reset is None:
        reset = _int(headers.get("ratelimit-reset"))
    if reset is not None:
        # Epoch seconds (GitHub, GitLab) or a delta in seconds (IETF draft).
        return float(reset) if reset >= _EPOCH_THRESHOLD else now_epoch + reset
    stamp = headers.get("ratelimit-resettime")
    if stamp:
        try:
            moment = parsedate_to_datetime(stamp)
        except (TypeError, ValueError, IndexError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.timestamp()
    return None


def parse_rate_limit_headers(headers: Mapping[str, str], now_epoch: float) -> RateLimitState | None:
    """Parse ``X-RateLimit-*`` and ``RateLimit-*``; ``headers`` keys must be lower-case.

    Absent or malformed values are ``None`` (``unknown``); no error is raised.
    """
    limit = _int(headers.get("x-ratelimit-limit"))
    if limit is None:
        limit = _int(headers.get("ratelimit-limit"))
    remaining = _int(headers.get("x-ratelimit-remaining"))
    if remaining is None:
        remaining = _int(headers.get("ratelimit-remaining"))
    state = RateLimitState(limit, remaining, _reset_epoch(headers, now_epoch))
    return state if state.known else None


def has_rate_limit_signal(status: int, headers: Mapping[str, str]) -> bool:
    """R24.9: HTTP 429, or 403 with ``*RateLimit-Remaining`` equal to 0 or a ``Retry-After``."""
    if status == 429:
        return True
    if status != 403:
        return False
    if "retry-after" in headers:
        return True
    remaining = _int(headers.get("x-ratelimit-remaining"))
    if remaining is None:
        remaining = _int(headers.get("ratelimit-remaining"))
    return remaining == 0


def decide(state: RateLimitState | None, now_epoch: float) -> RateLimitDecision:
    """Proceed, wait for a reset within 30 s, or fail when ``remaining`` is 0 and reset is later."""
    if state is None or state.remaining != 0 or state.reset_at is None:
        return RateLimitDecision("proceed")
    delta = state.reset_at - now_epoch
    if delta <= 0:
        return RateLimitDecision("proceed")
    if delta <= MAX_WAIT_SECONDS:
        return RateLimitDecision("wait", delta)
    return RateLimitDecision("fail")


class RateLimitTracker:
    """Bounded LRU map of the last observed Rate_Limit_State per key."""

    def __init__(self, max_keys: int = MAX_KEYS) -> None:
        self._max = max_keys
        self._states: OrderedDict[RateLimitKey, RateLimitState] = OrderedDict()
        self._lock = threading.Lock()

    def update(self, key: RateLimitKey, state: RateLimitState | None) -> None:
        if state is None:
            return
        with self._lock:
            self._states[key] = state
            self._states.move_to_end(key)
            while len(self._states) > self._max:
                self._states.popitem(last=False)

    def get(self, key: RateLimitKey) -> RateLimitState | None:
        with self._lock:
            state = self._states.get(key)
            if state is not None:
                self._states.move_to_end(key)
            return state

    def decide(self, key: RateLimitKey, now_epoch: float) -> RateLimitDecision:
        return decide(self.get(key), now_epoch)

    def info(self, key: RateLimitKey) -> dict[str, object]:
        """``limit``, ``remaining``, ``reset_at`` and ``source`` for ``get_rate_limit``."""
        state = self.get(key)
        if state is None:
            return {"limit": None, "remaining": None, "reset_at": None, "source": "unknown"}
        reset = (
            datetime.fromtimestamp(state.reset_at, tz=UTC).isoformat()
            if state.reset_at is not None
            else None
        )
        return {
            "limit": state.limit,
            "remaining": state.remaining,
            "reset_at": reset,
            "source": "response_headers",
        }

    def __len__(self) -> int:
        with self._lock:
            return len(self._states)
