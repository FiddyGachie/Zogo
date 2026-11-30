from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from agent_runtime.schemas.allowlist import register_schema


class StatusDeskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str
    mission_id: str


class StatusDeskOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str


def register_status_desk_schemas() -> None:
    from agent_runtime.schemas.allowlist import SCHEMA_ALLOWLIST

    if "StatusDeskInput" not in SCHEMA_ALLOWLIST:
        register_schema("StatusDeskInput", StatusDeskInput)
    if "StatusDeskOutput" not in SCHEMA_ALLOWLIST:
        register_schema("StatusDeskOutput", StatusDeskOutput)
