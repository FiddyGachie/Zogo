from __future__ import annotations

from policy.evaluator import PolicyRule


def status_desk_policy_rules(effective_ttl_seconds: int = 900) -> tuple[PolicyRule, ...]:
    del effective_ttl_seconds
    return (
        PolicyRule(
            rule_id="status-desk-notice-publish",
            app_id="status_desk",
            tool_name="status_desk_notice_publish",
            approval_mandatory=True,
            allow_self_approval=False,
            approval_ttl_seconds=900,
        ),
    )
