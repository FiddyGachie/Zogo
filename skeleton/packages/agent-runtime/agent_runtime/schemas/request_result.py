"""Agent runtime request/result contracts."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from model_gateway.interfaces import Usage
from pydantic import BaseModel, ConfigDict, Field

from ..run.cancel import CancelToken
from .errors import RunErrorCode
from .untrusted import UntrustedBlock


class RuntimeContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tenant_id: UUID
    app_id: str
    mission_id: UUID
    task_id: UUID
    actor_issuer: str
    actor_subject: str
    actor_role: str
    correlation_id: str
    granted_permissions: frozenset[str] = frozenset()


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_index: int = Field(ge=0)
    tool_name: str
    tool_version: str
    target_resource: str
    operation: str
    parameters: dict[str, object]


class AgentError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: RunErrorCode
    message: str
    correlation_id: str
    details: list[dict[str, object]] = Field(default_factory=list)


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: str
    agent_version: str
    runtime_context: RuntimeContext
    input: dict[str, object]
    untrusted_blocks: list[UntrustedBlock] = Field(default_factory=list)
    mission_token_budget_remaining: int = Field(ge=0)
    cancellation: CancelToken = Field(exclude=True, default_factory=lambda: CancelToken())


class AgentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    outcome: Literal["completed", "failed", "timeout", "schema_invalid"]
    output: dict[str, object] | None = None
    evidence_refs: list[UUID] = Field(default_factory=list)
    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    usage: Usage
    steps: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    repair_attempts: int = Field(ge=0)
    budget_exhausted: (
        Literal[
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
        | None
    ) = None
    model_profile_used: str
    fallback_used: bool = False
    error: AgentError | None = None
