"""Shared tool adapter and context types."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ToolOutcome(StrEnum):
    COMPLETED = "completed"
    DEFINITIVE_NOT_APPLIED = "definitive_not_applied"
    UNKNOWN = "unknown"


class DefinitiveAdapterError(Exception):
    """Raised when an adapter proves that no external provider call was made."""


class ToolScopeViolation(Exception):
    pass


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: ToolOutcome
    provider_call_made: bool
    output: dict[str, Any] | None = None
    error_code: str | None = None


class FencedTx:
    pass


FencedTxFactory = Any


class ToolContext(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        arbitrary_types_allowed=True,
        frozen=True,
    )
    tenant_id: str
    app_id: str
    mission_id: str
    task_id: str
    actor_issuer: str
    actor_subject: str
    actor_role: str
    correlation_id: str
    tool_invocation_id: str
    fenced_tx_factory: FencedTxFactory | None = Field(default=None, exclude=True, repr=False)


class FencedTxProvider(Protocol):
    def for_registration(self, registration: object) -> FencedTxFactory | None:
        ...


class ToolAdapter(Protocol):
    name: str
    version: str
    permissions: frozenset[str]

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        ...

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        ...
