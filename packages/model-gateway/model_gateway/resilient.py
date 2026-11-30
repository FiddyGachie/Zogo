"""Retry, profile-gating and rate-limit wrapper."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass

from .errors import ModelGatewayError
from .interfaces import ModelGateway, ModelRequest, ModelResponse
from .profiles import ProfileRegistry


@dataclass(frozen=True)
class RetryBudget:
    remaining: int

    def charge(self) -> None:
        if self.remaining <= 0:
            raise ModelGatewayError("model_unavailable")


class TokenBucket:
    def __init__(self, rpm: int, *, clock: callable = time.monotonic) -> None:
        self.capacity = max(1.0, float(rpm))
        self.refill = float(rpm) / 60.0
        self.tokens = self.capacity
        self.clock = clock
        self.updated = clock()

    def delay_for_one(self, max_wait: float) -> float:
        now = self.clock()
        elapsed = max(0.0, now - self.updated)
        self.updated = now
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill)
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return 0.0
        delay = (1.0 - self.tokens) / self.refill
        if delay > max_wait:
            raise ModelGatewayError("model_rate_limited")
        self.tokens = 0.0
        return delay


class ResilientGateway:
    def __init__(
        self,
        inner: ModelGateway,
        profiles: ProfileRegistry,
        *,
        retry_budget: int = 2,
        random_source: random.Random | None = None,
        clock: callable = time.monotonic,
        max_wait_seconds: float = 10.0,
        default_rpm: int = 60,
    ) -> None:
        self.inner = inner
        self.profiles = profiles
        self.retry_budget = retry_budget
        self.random = random_source or random.Random()
        self.clock = clock
        self.max_wait_seconds = max_wait_seconds
        self.default_rpm = default_rpm
        self._buckets: dict[str, TokenBucket] = {}

    def bind(self, retry_budget: RetryBudget) -> "ResilientGateway":
        copied = ResilientGateway(
            self.inner,
            self.profiles,
            retry_budget=retry_budget.remaining,
            random_source=self.random,
            clock=self.clock,
            max_wait_seconds=self.max_wait_seconds,
            default_rpm=self.default_rpm,
        )
        copied._buckets = self._buckets
        return copied

    async def generate(self, request: ModelRequest) -> ModelResponse:
        profile = self.profiles.get(request.profile_id)
        status = self.profiles.status(request.profile_id)
        if status.status != "enabled":
            raise ModelGatewayError("provider_not_enabled")
        bucket = self._buckets.setdefault(
            request.profile_id,
            TokenBucket(profile.rate_limit_rpm or self.default_rpm, clock=self.clock),
        )
        delay = bucket.delay_for_one(self.max_wait_seconds)
        if delay:
            await asyncio.sleep(delay)

        last_error: ModelGatewayError | None = None
        retries = 0
        while True:
            try:
                return await self.inner.generate(request)
            except ModelGatewayError as error:
                last_error = error
                if not error.retryable or retries >= self.retry_budget:
                    raise
                retries += 1
                backoff = min(8.0, 0.5 * (2 ** (retries - 1)))
                await asyncio.sleep(self.random.random() * backoff)
