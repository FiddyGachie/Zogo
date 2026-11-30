"""Deterministic fake model gateway."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Literal

from .errors import ModelGatewayError
from .interfaces import ModelRequest, ModelResponse, ModelToolCall, Usage
from .usage import estimate_tokens


class ScriptExhaustedError(RuntimeError):
    pass


def estimate_request_tokens(content: str | None) -> int:
    return estimate_tokens(content or "")


class FakeModelGateway:
    def __init__(
        self,
        script: list[
            ModelResponse
            | ModelGatewayError
            | tuple[Literal["text"], str]
            | tuple[Literal["structured"], dict[str, object]]
            | tuple[Literal["tool"], list[ModelToolCall]]
            | tuple[Literal["delay"], float]
        ]
        | None = None,
        *,
        virtual_clock: Callable[[], float] | None = None,
        clock_advance: Callable[[float], None] | None = None,
    ) -> None:
        self._script = list(script or [])
        self._index = 0
        self.requests: list[ModelRequest] = []
        self._clock = virtual_clock or (lambda: 0.0)
        self._advance = clock_advance or (lambda seconds: None)

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self._index >= len(self._script):
            raise ScriptExhaustedError("fake model gateway script exhausted")
        step = self._script[self._index]
        self._index += 1
        if isinstance(step, ModelGatewayError):
            raise step
        if isinstance(step, ModelResponse):
            return step
        if isinstance(step, tuple) and step[0] == "delay":
            self._advance(float(step[1]))
            await asyncio.sleep(0)
            return await self.generate(request)
        if isinstance(step, tuple) and step[0] == "text":
            return self._response(str(step[1]), profile_id=request.profile_id)
        if isinstance(step, tuple) and step[0] == "structured":
            return self._response(None, parsed=dict(step[1]), profile_id=request.profile_id)
        if isinstance(step, tuple) and step[0] == "tool":
            calls = list(step[1])
            return self._response(
                None,
                tool_calls=calls,
                finish_reason="tool_calls",
                profile_id=request.profile_id,
            )
        raise ValueError("invalid fake model gateway script step")

    def _response(
        self,
        content: str | None,
        *,
        parsed: dict[str, object] | None = None,
        tool_calls: list[ModelToolCall] | None = None,
        finish_reason: Literal["stop", "tool_calls", "length", "content_filter"] = "stop",
        profile_id: str,
    ) -> ModelResponse:
        usage = Usage(
            tokens_in=estimate_request_tokens(content),
            tokens_out=estimate_request_tokens(content),
            cost_micro_usd=0,
            usage_source="estimated",
        )
        return ModelResponse(
            content=content,
            parsed=parsed,
            tool_calls=tool_calls or [],
            finish_reason=finish_reason,
            usage=usage,
            profile_id_used=profile_id,
        )
