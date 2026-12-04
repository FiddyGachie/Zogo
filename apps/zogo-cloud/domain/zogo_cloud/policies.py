"""Cloud default policy rules and mandatory approval startup check."""

from __future__ import annotations

from uuid import UUID

from mission_core.domain.models import ActionContext, Sensitivity
from policy.evaluator import PolicyRule, evaluate


def default_policy_rules(effective_ttl_seconds: int = 900) -> tuple[PolicyRule, ...]:
    return tuple(
        PolicyRule(
            rule_id=f"cloud-write-{tool_name}",
            app_id="cloud",
            tool_name=tool_name,
            approval_mandatory=True,
            allow_self_approval=False,
            approval_ttl_seconds=effective_ttl_seconds,
        )
        for tool_name in ("cloud_issue_create", "cloud_patch_propose")
    )


def self_check(effective_ttl_seconds: int = 900) -> dict[str, str]:
    rules = default_policy_rules(effective_ttl_seconds)
    result: dict[str, str] = {}
    for tool_name in ("cloud_issue_create", "cloud_patch_propose"):
        context = ActionContext(
            tenant_id=UUID("00000000-0000-0000-0000-000000000001"),
            app_id="cloud",
            actor_issuer="zogo-local",
            actor_subject="policy-self-check",
            actor_role="member",
            mission_id=UUID("00000000-0000-0000-0000-000000000002"),
            tool_name=tool_name,
            tool_version="1",
            resource="cloud:self-check",
            operation="write",
        )
        decision = evaluate(
            context,
            Sensitivity.WRITE,
            rules,
            effective_ttl_seconds,
            approval_mandatory=True,
        )
        result[tool_name] = decision.reason_code
    return result
