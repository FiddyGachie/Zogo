"""Pydantic contracts for provider-neutral model calls."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_micro_usd: int = Field(ge=0)
    usage_source: Literal["provider", "estimated"]


class ToolDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    description: str
    input_schema: dict[str, object]


class ModelMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    role: Literal["system", "user", "assistant", "tool"]
    content: str


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str
    messages: list[ModelMessage]
    tools: list[ToolDeclaration] = Field(default_factory=list)
    response_schema: dict[str, object] | None = None
    max_output_tokens: int = Field(ge=1)
    temperature: float = Field(ge=0, le=2)
    correlation_id: str


class ModelToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    call_id: str
    name: str
    arguments: dict[str, object]


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str | None = None
    parsed: dict[str, object] | None = None
    tool_calls: list[ModelToolCall] = Field(default_factory=list)
    finish_reason: Literal["stop", "tool_calls", "length", "content_filter"]
    usage: Usage
    profile_id_used: str
    provider_request_id: str | None = None


class ModelGateway(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResponse:
        ...
