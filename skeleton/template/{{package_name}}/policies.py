"""Default policy rules of {{app_title}}.

The policy evaluator is deterministic and deny-by-default for anything write-capable. A
``PolicyRule`` only ever allows; there is no deny rule. Reads are governed by the tool's
``permissions``. The rule below documents the shape for a read tool.

For a write-capable tool, add a rule with ``approval_mandatory=True`` and
``allow_self_approval=False``, with ``approval_ttl_seconds`` at or below the effective TTL
(``ZOGO_APPROVAL_TTL_SECONDS_{{APP_ID}}``, default 900). A rule whose TTL exceeds the effective
TTL is refused (``approval_ttl_mismatch``).
"""

from __future__ import annotations

from policy.evaluator import PolicyRule

from .tools import ITEMS_LIST_TOOL

APP_ID = "{{app_id}}"


def build_policy_rules() -> tuple[PolicyRule, ...]:
    return (
        PolicyRule(
            rule_id="{{app_id}}-items-list-read",
            app_id=APP_ID,
            tool_name=ITEMS_LIST_TOOL,
            resource_pattern="{{app_id}}:items",
            operation="list",
            approval_mandatory=False,
        ),
    )
