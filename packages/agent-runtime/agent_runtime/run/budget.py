"""Execution budgets and monotonic counters."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal


BudgetKind = Literal[
    "wall_time",
    "steps",
    "tool_calls",
    "tokens",
    "cost",
    "model_retries",
    "repair_attempts",
    "denied_tool_calls",
    "delegation_depth",
    "delegated_calls",
]


@dataclass(frozen=True)
class BudgetLimits:
    wall_time: int
    steps: int
    tool_calls: int
    tokens: int
    cost: int
    model_retries: int
    repair_attempts: int
    denied_tool_calls: int
    delegation_depth: int
    delegated_calls: int


class BudgetExhausted(RuntimeError):
    def __init__(self, kind: BudgetKind) -> None:
        super().__init__(kind)
        self.kind = kind


class BudgetMeter:
    def __init__(self, limits: BudgetLimits) -> None:
        self.limits = limits
        self.steps = 0
        self.tool_calls = 0
        self.tokens = 0
        self.cost = 0
        self.model_retries = 0
        self.repair_attempts = 0
        self.denied_tool_calls = 0
        self.delegation_depth = 0
        self.delegated_calls = 0
        self.started = time.monotonic()

    def before_model_request(self, max_output_tokens: int) -> int:
        if time.monotonic() - self.started >= self.limits.wall_time:
            raise BudgetExhausted("wall_time")
        if self.steps >= self.limits.steps:
            raise BudgetExhausted("steps")
        if self.tokens >= self.limits.tokens:
            raise BudgetExhausted("tokens")
        if self.cost >= self.limits.cost:
            raise BudgetExhausted("cost")
        self.steps += 1
        remaining = max(0, self.limits.tokens - self.tokens)
        return min(max_output_tokens, remaining)

    def after_usage(self, tokens_in: int, tokens_out: int, cost: int) -> None:
        self.tokens += tokens_in + tokens_out
        self.cost += cost
        if self.tokens > self.limits.tokens:
            raise BudgetExhausted("tokens")
        if self.cost > self.limits.cost:
            raise BudgetExhausted("cost")

    def charge_tool_call(self) -> None:
        if self.tool_calls >= self.limits.tool_calls:
            raise BudgetExhausted("tool_calls")
        self.tool_calls += 1

    def charge_denied(self) -> None:
        self.denied_tool_calls += 1
        if self.denied_tool_calls >= self.limits.denied_tool_calls:
            raise BudgetExhausted("denied_tool_calls")

    def charge_repair(self) -> None:
        if self.repair_attempts >= self.limits.repair_attempts:
            raise BudgetExhausted("repair_attempts")
        self.repair_attempts += 1
