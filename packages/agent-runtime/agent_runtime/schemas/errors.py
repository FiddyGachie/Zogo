"""Closed run-error table."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


RunErrorCode = Literal[
    "agent_not_found",
    "agent_input_invalid",
    "agent_output_invalid",
    "agent_evidence_reference_unresolved",
    "agent_budget_exhausted",
    "agent_timeout",
    "agent_tool_denied_limit",
    "agent_model_unavailable",
    "agent_model_timeout",
    "agent_model_rate_limited",
    "agent_model_auth_failed",
    "agent_model_request_invalid",
    "agent_model_response_invalid",
    "agent_provider_not_enabled",
    "agent_delegation_limit",
    "agent_delegation_cycle",
    "agent_cancelled",
    "agent_lease_lost",
    "agent_run_orphaned",
    "agent_internal_error",
]


ERROR_TABLE: dict[str, tuple[str, str]] = {
    "agent_not_found": ("failed", "No definition for the requested agent."),
    "agent_input_invalid": ("failed", "Agent input validation failed."),
    "agent_output_invalid": ("schema_invalid", "Agent output did not validate."),
    "agent_evidence_reference_unresolved": (
        "schema_invalid",
        "An evidence reference could not be resolved.",
    ),
    "agent_budget_exhausted": ("failed", "An execution budget was exhausted."),
    "agent_timeout": ("timeout", "The agent run timed out."),
    "agent_tool_denied_limit": ("failed", "Denied tool-call limit reached."),
    "agent_model_unavailable": ("failed", "The model provider is unavailable."),
    "agent_model_timeout": ("failed", "The model request timed out."),
    "agent_model_rate_limited": ("failed", "The model provider is rate limited."),
    "agent_model_auth_failed": ("failed", "The model provider rejected authentication."),
    "agent_model_request_invalid": ("failed", "The model request was invalid."),
    "agent_model_response_invalid": ("failed", "The model response was invalid."),
    "agent_provider_not_enabled": ("failed", "The model profile is not enabled."),
    "agent_delegation_limit": ("failed", "Delegation limit reached."),
    "agent_delegation_cycle": ("failed", "Delegation cycle detected."),
    "agent_cancelled": ("failed", "The agent run was cancelled."),
    "agent_lease_lost": ("failed", "The worker lease was lost."),
    "agent_run_orphaned": ("failed", "The agent run was orphaned."),
    "agent_internal_error": ("failed", "An internal runtime error occurred."),
}
