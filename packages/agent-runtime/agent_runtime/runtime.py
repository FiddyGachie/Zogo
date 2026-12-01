"""Framework-neutral agent runtime interface and deterministic fake."""

from __future__ import annotations

from typing import Protocol
from uuid import uuid4

from model_gateway.interfaces import Usage

from .schemas.request_result import AgentRequest, AgentResult

__all__ = ["AgentRequest", "AgentResult", "AgentRuntime", "FakeRuntime"]


class AgentRuntime(Protocol):
    async def execute(self, request: AgentRequest) -> AgentResult: ...


class FakeRuntime:
    """Deterministic test runtime with no model or Strands import."""

    def __init__(self, results: list[AgentResult] | None = None) -> None:
        self.results = list(results or [])
        self.inputs: list[AgentRequest] = []

    async def execute(self, request: AgentRequest) -> AgentResult:
        self.inputs.append(request)
        if self.results:
            return self.results.pop(0)
        return AgentResult(
            run_id=uuid4(),
            outcome="completed",
            output={"tasks": []},
            usage=Usage(
                tokens_in=0,
                tokens_out=0,
                cost_micro_usd=0,
                usage_source="estimated",
            ),
            steps=0,
            tool_calls=0,
            repair_attempts=0,
            model_profile_used="fake",
        )
