"""Tool registry and policy evaluator tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import (
    ActionContext,
    Sensitivity,
    ToolRegistration,
    ToolRegistrationError,
)
from mission_core.registry.tools import ToolRegistry
from policy.evaluator import PolicyRule, evaluate
from policy.policy_startup import disabled_mandatory_tools


class _Adapter:
    name = "cloud_issue_create"
    version = "1"
    permissions = frozenset({"cloud.issue.write"})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return str(arguments), "create"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        return ToolResult(outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={})


def _registration(name: str = "cloud_issue_create") -> ToolRegistration:
    return ToolRegistration(
        name=name,
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=frozenset({"cloud.issue.write"}),
        sensitivity=Sensitivity.WRITE,
        idempotent_safe=False,
        description="Create an issue",
    )


def test_tool_registry_accepts_underscore_name_and_rejects_dot() -> None:
    registry = ToolRegistry()
    registry.register(_registration(), _Adapter())
    assert registry.resolve("cloud_issue_create", "1") is not None
    with pytest.raises(ToolRegistrationError):
        registry.register(_registration("cloud.issue.create"), _Adapter())


def _context(app_id: str = "cloud") -> ActionContext:
    return ActionContext(
        tenant_id=uuid4(),
        app_id=app_id,
        actor_issuer="issuer",
        actor_subject="alice",
        actor_role="member",
        mission_id=uuid4(),
        tool_name="cloud_issue_create",
        tool_version="1",
        resource="repo",
        operation="create",
    )


def test_policy_default_deny_and_allow_rule() -> None:
    context = _context()
    denied = evaluate(context, Sensitivity.WRITE, (), 900)
    assert denied.decision == "deny"
    allowed = evaluate(
        context,
        Sensitivity.READ,
        (PolicyRule("r1", "cloud", tool_name="cloud_issue_create"),),
        900,
    )
    assert allowed.decision == "allow"


def test_mandatory_approval_never_removed_by_rule() -> None:
    decision = evaluate(
        _context("home"),
        Sensitivity.PRODUCTION_CHANGE,
        (PolicyRule("r1", "home", approval_ttl_seconds=300),),
        300,
        approval_mandatory=True,
    )
    assert decision.decision == "require_approval"


def test_mandatory_approval_startup_check() -> None:
    disabled = disabled_mandatory_tools(
        (("cloud_issue_create", Sensitivity.PRODUCTION_CHANGE),),
        lambda tool_name: _context(),
        (),
        900,
    )
    assert disabled == frozenset()
