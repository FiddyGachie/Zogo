"""Fixed cloud security investigator agent definition."""

from __future__ import annotations

from zogo_agent_runtime.schemas.definition import AgentDefinition, ToolRef


def get_investigator_agent(model_profile: str = "cloud-investigator") -> AgentDefinition:
    return AgentDefinition(
        agent_id="cloud_security_investigator",
        version="1.0.0",
        objective="Explain existing Cloud findings and cite only persisted evidence.",
        instructions="Use only the allowlisted read tools and persisted evidence. Never invent facts or change a finding.",  # noqa: E501
        input_schema="CloudInvestigationInput",
        output_schema="CloudInvestigationOutput",
        model_profile=model_profile,
        tool_allowlist=[
            ToolRef(name="cloud_findings_list", version="1"),
            ToolRef(name="cloud_graph_get_paths", version="1"),
            ToolRef(name="cloud_evidence_get_excerpt", version="1"),
            ToolRef(name="cloud_repo_read_file", version="1"),
        ],
        permission_scope=frozenset(
            {"cloud.findings.read", "cloud.graph.read", "cloud.evidence.read", "cloud.repo.read"}
        ),
        timeout_seconds=120,
        max_steps=20,
        max_tool_calls=30,
        token_budget=100000,
        cost_budget_micro_usd=500000,
        max_repair_attempts=2,
        verification_expectations=[
            "cld.evidence_complete",
            "cld.edges_cited",
            "cld.score_recomputation",
            "cld.no_secret_values",
            "cld.claims_policy",
            "cld.commit_pinned",
        ],
    )
