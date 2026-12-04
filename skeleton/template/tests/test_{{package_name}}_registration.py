# ruff: noqa: S101
"""The scaffold registers cleanly with the real platform and stays deny-by-default."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest

# A straight import sorts before every `from` import, so the order stays valid for any app id.
import zogo_api.app_registration as app_registration
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome
from mission_core.domain.models import ActionContext, Sensitivity
from mission_core.services.verification_engine import (
    VerificationContext,
    VerificationRuleResult,
    check_result,
)
from platform_core.registry import AppRegistry
from policy.evaluator import evaluate
from {{package_name}}.app import MODULES, get_app
from {{package_name}}.mission_types import (
    APP_ID,
    ITEMS_READABLE_RULE,
    ITEMS_READABLE_VERIFIER,
    REVIEW_MISSION_TYPE,
)
from {{package_name}}.models import {{AppTitle}}ItemCreate
from {{package_name}}.policies import build_policy_rules
from {{package_name}}.registration import register_{{app_id}}
from {{package_name}}.services import {{AppTitle}}Service
from {{package_name}}.tools import (
    ITEMS_LIST_TOOL,
    ITEMS_READ_PERMISSION,
    ItemsListAdapter,
    build_tool_entries,
    build_tool_registrations,
    example_write_registration,
)
from {{package_name}}.verifiers import ItemsReadableVerifier, build_verifiers

build_app_registries = app_registration.build_app_registries


def _tool_context(tenant_id: UUID) -> ToolContext:
    return ToolContext(
        tenant_id=str(tenant_id),
        app_id=APP_ID,
        mission_id=str(uuid4()),
        task_id=str(uuid4()),
        actor_issuer="zogo-local",
        actor_subject="tester",
        actor_role="member",
        correlation_id="corr-0001",
        tool_invocation_id=str(uuid4()),
    )


def _action(tool_name: str, resource: str, operation: str) -> ActionContext:
    return ActionContext(
        tenant_id=uuid4(),
        app_id=APP_ID,
        actor_issuer="zogo-local",
        actor_subject="tester",
        actor_role="member",
        mission_id=uuid4(),
        tool_name=tool_name,
        tool_version="1",
        resource=resource,
        operation=operation,
    )


def test_definition_passes_platform_manifest_validation() -> None:
    manifest = AppRegistry().register_definition(get_app())
    assert manifest.app_id == APP_ID
    assert manifest.storage_prefix == f"{APP_ID}/"
    assert set(manifest.modules) == set(MODULES)
    assert manifest.required_permissions, "declare the permissions your tools use"


def test_register_hook_fills_all_five_registries() -> None:
    registries = build_app_registries()
    register_{{app_id}}(registries)
    assert [t.name for t in registries.tools.registrations()] == [ITEMS_LIST_TOOL]
    assert registries.mission_types.catalog().get(APP_ID, REVIEW_MISSION_TYPE) is not None
    rules = registries.mission_types.rule_registry().rules_for(APP_ID, REVIEW_MISSION_TYPE)
    assert [rule.rule_id for rule in rules] == [ITEMS_READABLE_RULE]
    assert set(registries.verifiers.to_mapping()) == {ITEMS_READABLE_VERIFIER}
    assert [r.rule_id for r in registries.policy_rules.rules()] == [
        rule.rule_id for rule in build_policy_rules()
    ]


def test_registering_twice_is_refused() -> None:
    registries = build_app_registries()
    register_{{app_id}}(registries)
    with pytest.raises(SystemExit) as info:
        register_{{app_id}}(registries)
    assert info.value.code == 1


def test_every_required_rule_names_a_registered_verifier() -> None:
    registries = build_app_registries()
    register_{{app_id}}(registries)
    names = set(registries.verifiers.to_mapping())
    rules = registries.mission_types.rule_registry().rules_for(APP_ID, REVIEW_MISSION_TYPE)
    assert rules and all(rule.verifier in names for rule in rules if rule.required)


def test_only_read_tools_are_enabled_by_default() -> None:
    registrations = build_tool_registrations()
    assert registrations
    assert all(r.sensitivity is Sensitivity.READ for r in registrations)
    assert all(r.idempotent_safe and not r.approval_mandatory for r in registrations)
    assert [e.registration.name for e in build_tool_entries()] == [r.name for r in registrations]


def test_write_tool_pattern_requires_approval_and_has_no_adapter() -> None:
    write = example_write_registration()
    assert write.sensitivity is Sensitivity.WRITE
    assert write.approval_mandatory and not write.idempotent_safe
    assert write.name not in {e.registration.name for e in build_tool_entries()}


def test_tool_input_schema_cannot_carry_a_tenant() -> None:
    for registration in build_tool_registrations():
        assert registration.input_schema.get("additionalProperties") is False
        assert "tenant_id" not in registration.input_schema.get("properties", {})  # type: ignore[operator]


def test_write_without_a_matching_rule_is_denied() -> None:
    decision = evaluate(
        _action(example_write_registration().name, "{{app_id}}:items", "create"),
        Sensitivity.WRITE,
        build_policy_rules(),
        effective_ttl_seconds=900,
        approval_mandatory=True,
    )
    assert decision.decision == "deny"
    assert decision.reason_code == "no_matching_rule"


def test_read_requires_the_declared_permission() -> None:
    context = _action(ITEMS_LIST_TOOL, "{{app_id}}:items", "list")
    required = frozenset({ITEMS_READ_PERMISSION})
    denied = evaluate(
        context, Sensitivity.READ, build_policy_rules(), 900, required_permissions=required
    )
    allowed = evaluate(
        context,
        Sensitivity.READ,
        build_policy_rules(),
        900,
        granted_permissions=required,
        required_permissions=required,
    )
    assert (denied.decision, denied.reason_code) == ("deny", "permission_missing")
    assert allowed.decision == "allow"


def test_adapter_reads_only_the_tenant_of_the_context(
    service: {{AppTitle}}Service, tenant_a: UUID, tenant_b: UUID
) -> None:
    service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="visible-to-a"))
    service.create_item(tenant_b, {{AppTitle}}ItemCreate(name="visible-to-b"))
    adapter = ItemsListAdapter(lambda: service)
    result = asyncio.run(adapter.execute(_tool_context(tenant_a), {}))
    assert result.outcome is ToolOutcome.COMPLETED
    assert result.provider_call_made is False
    assert result.output is not None
    assert [row["name"] for row in result.output["items"]] == ["visible-to-a"]
    assert adapter.describe_target({}) == ("{{app_id}}:items", "list")


def test_verifier_without_evidence_can_never_pass(
    service: {{AppTitle}}Service, tenant_a: UUID
) -> None:
    verifier = ItemsReadableVerifier(lambda: service)
    ctx = VerificationContext(
        tenant_id=tenant_a,
        app_id=APP_ID,
        mission_id=uuid4(),
        rule_id=ITEMS_READABLE_RULE,
        expected={"readable": True},
    )
    result = asyncio.run(verifier.verify(ctx))
    assert result.observed == {"readable": True}
    assert result.evidence_ids == ()
    verdict = check_result(
        VerificationRuleResult(
            ITEMS_READABLE_RULE, True, result.observed, ctx.expected, evidence_observed=False
        )
    )
    assert verdict == "failed"


def test_verifier_skips_when_the_source_cannot_be_read(tenant_a: UUID) -> None:
    def broken() -> {{AppTitle}}Service:
        raise RuntimeError("repository offline")

    ctx = VerificationContext(
        tenant_id=tenant_a,
        app_id=APP_ID,
        mission_id=uuid4(),
        rule_id=ITEMS_READABLE_RULE,
        expected={"readable": True},
    )
    result = asyncio.run(build_verifiers(broken)[ITEMS_READABLE_VERIFIER].verify(ctx))
    assert result.skipped_reason == "source_read_unavailable"
    assert result.observed is None
