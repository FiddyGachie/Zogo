"""Typed agent definition and explicit registry model."""

from __future__ import annotations

import re
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .allowlist import SCHEMA_ALLOWLIST


PERMISSION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
PROHIBITED_PERMISSIONS = frozenset(
    {"shell", "filesystem", "network_unrestricted", "cloud_admin"}
)


class ToolRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    version: str = Field(min_length=1)


class AgentDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    agent_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    objective: str = Field(min_length=1, max_length=2000)
    instructions: str = Field(min_length=1, max_length=8000)
    input_schema: str
    output_schema: str
    model_profile: str
    tool_allowlist: list[ToolRef] = Field(default_factory=list, max_length=50)
    permission_scope: frozenset[str] = frozenset()
    timeout_seconds: int = Field(ge=1, le=1800)
    max_steps: int = Field(ge=1, le=100)
    max_tool_calls: int = Field(ge=0, le=200)
    token_budget: int = Field(ge=1000, le=10000000)
    cost_budget_micro_usd: int = Field(ge=0, le=100000000)
    max_repair_attempts: int = Field(ge=0, le=5)
    verification_expectations: list[str] = Field(default_factory=list)
    delegates_to: list[tuple[str, str]] = Field(default_factory=list)
    delegation_rationale: str = ""
    allowed_fallback_profiles: list[str] = Field(default_factory=list)

    def to_manifest_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    @classmethod
    def from_manifest_json(cls, text: str) -> "AgentDefinition":
        data = json.loads(text)
        cls._reject_secret_keys(data)
        return cls.model_validate(data)

    @staticmethod
    def _reject_secret_keys(value: object) -> None:
        forbidden = {"secret", "password", "token", "api_key"}
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in forbidden:
                    raise ValueError("invalid_agent_definition")
                AgentDefinition._reject_secret_keys(item)
        elif isinstance(value, list):
            for item in value:
                AgentDefinition._reject_secret_keys(item)

    @model_validator(mode="after")
    def validate_cross_fields(self) -> "AgentDefinition":
        if self.input_schema not in SCHEMA_ALLOWLIST:
            raise ValueError("input_schema is not allowlisted")
        if self.output_schema not in SCHEMA_ALLOWLIST:
            raise ValueError("output_schema is not allowlisted")
        if any(p in PROHIBITED_PERMISSIONS or not PERMISSION_PATTERN.fullmatch(p) for p in self.permission_scope):
            raise ValueError("invalid permission_scope")
        seen: set[tuple[str, str]] = set()
        for ref in self.tool_allowlist:
            key = (ref.name, ref.version)
            if key in seen:
                raise ValueError("duplicate tool_allowlist entry")
            seen.add(key)
        if not self.verification_expectations and not self.tool_allowlist:
            pass
        if self.delegates_to and not 1 <= len(self.delegation_rationale) <= 500:
            raise ValueError("delegation_rationale_required")
        return self
