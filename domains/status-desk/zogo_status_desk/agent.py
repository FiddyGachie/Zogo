from __future__ import annotations

from agent_runtime.schemas.definition import AgentDefinition, ToolRef
from .schemas import register_status_desk_schemas


def get_status_desk_agent(model_profile: str = "fake") -> AgentDefinition:
    register_status_desk_schemas()
    return AgentDefinition(
        agent_id="status_desk_investigator",
        version="1.0.0",
        objective="Review component status and draft an approved notice.",
        instructions="Use only Status Desk read tools. Never publish or invent evidence without approval.",
        input_schema="StatusDeskInput",
        output_schema="StatusDeskOutput",
        model_profile=model_profile,
        tool_allowlist=[
            ToolRef(name="status_desk_components_list", version="1"),
            ToolRef(name="status_desk_notice_read_back", version="1"),
        ],
        permission_scope=frozenset(
            {"status_desk.components.read", "status_desk.notice.read"}
        ),
        timeout_seconds=60,
        max_steps=10,
        max_tool_calls=10,
        token_budget=20000,
        cost_budget_micro_usd=50000,
        max_repair_attempts=1,
        verification_expectations=["notice_digest_matches"],
    )
