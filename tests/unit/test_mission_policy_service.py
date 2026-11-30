"""PolicyEvaluator and PolicyService unit tests (task 7.4). Fakes only, no database."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from uuid import UUID, uuid4

import pytest
from mission_core.domain.models import (
    ActionContext,
    ScopeViolationError,
    Sensitivity,
    ToolRegistration,
)
from policy.evaluator import PolicyRule, evaluate
from policy.repositories import parse_rule
from policy.service import PolicyService

TENANT = uuid4()


class _Settings:
    approval_ttl_seconds = 900


def _ctx(
    app_id: str = "cloud",
    role: str = "member",
    issuer: str = "iss",
    tenant: UUID = TENANT,
    tool: str = "t_tool",
) -> ActionContext:
    return ActionContext(
        tenant_id=tenant,
        app_id=app_id,
        actor_issuer=issuer,
        actor_subject="alice",
        actor_role=role,
        mission_id=UUID(int=7),
        tool_name=tool,
        tool_version="1",
        resource="repo/x",
        operation="run",
    )


def _tool(
    sensitivity: Sensitivity, mandatory: bool = False, perms: str = "p.read"
) -> ToolRegistration:
    return ToolRegistration(
        name="t_tool",
        version="1",
        input_schema={},
        output_schema={},
        permissions=frozenset({perms}),
        sensitivity=sensitivity,
        idempotent_safe=sensitivity == Sensitivity.READ,
        description="d",
        approval_mandatory=mandatory,
    )


class _Rules:
    def __init__(self, *rules: PolicyRule) -> None:
        self.rules = rules
        self.loads = 0

    def load_rules(self) -> tuple[PolicyRule, ...]:
        self.loads += 1
        return self.rules


class _Sink:
    def __init__(self, fail: bool = False) -> None:
        self.rows: list[dict[str, object]] = []
        self.fail = fail

    def insert_decision(
        self,
        mission_id: UUID,
        task_id: UUID | None,
        action_context: dict[str, object],
        decision: str,
        reason_code: str,
        policy_version: str,
        correlation_id: str,
    ) -> None:
        if self.fail:
            raise RuntimeError("db down")
        self.rows.append(
            {
                "context": action_context,
                "decision": decision,
                "reason": reason_code,
                "version": policy_version,
                "corr": correlation_id,
            }
        )


def _service(
    rules: _Rules,
    sink: _Sink,
    app: str = "cloud",
    environ: Mapping[str, str] | None = None,
) -> PolicyService:
    return PolicyService(TENANT, app, rules, sink, _Settings(), environ or {})


@pytest.mark.parametrize("sensitivity", list(Sensitivity))
def test_no_matching_rule_per_sensitivity(sensitivity: Sensitivity) -> None:
    decision = evaluate(
        _ctx(),
        sensitivity,
        (),
        900,
        granted_permissions=frozenset({"p.read"}),
        required_permissions=frozenset({"p.read"}),
    )
    if sensitivity == Sensitivity.READ:
        assert (decision.decision, decision.reason_code) == ("allow", "read_allowed")
    else:
        assert (decision.decision, decision.reason_code) == ("deny", "no_matching_rule")


def test_read_without_permission_is_denied() -> None:
    decision = evaluate(_ctx(), Sensitivity.READ, (), 900, required_permissions=frozenset({"x"}))
    assert decision.reason_code == "permission_missing"


def test_role_insufficient_for_write_but_not_read() -> None:
    rules = (PolicyRule("r1", "cloud", tool_name="t_tool"),)
    assert evaluate(_ctx(role="viewer"), Sensitivity.WRITE, rules, 900).reason_code == (
        "role_insufficient"
    )
    assert evaluate(_ctx(role="viewer"), Sensitivity.READ, rules, 900).decision == "allow"


def test_write_rule_allows_and_class_requires_approval() -> None:
    rules = (PolicyRule("r1", "cloud", tool_name="t_tool"),)
    assert evaluate(_ctx(), Sensitivity.WRITE, rules, 900).decision == "allow"
    for sens in (
        Sensitivity.DESTRUCTIVE,
        Sensitivity.SECURITY_CONTROL,
        Sensitivity.PRODUCTION_CHANGE,
        Sensitivity.DEVICE_ACTUATION,
    ):
        assert evaluate(_ctx(), sens, rules, 900).decision == "require_approval"


def test_mandatory_read_tool_requires_approval_and_rule_cannot_lower_it() -> None:
    rules = (PolicyRule("r1", "cloud", tool_name="t_tool", allow_self_approval=True),)
    for rule_set in ((), rules):
        decision = evaluate(_ctx(), Sensitivity.READ, rule_set, 900, approval_mandatory=True)
        assert (decision.decision, decision.reason_code) == (
            "require_approval",
            "approval_mandatory",
        )


def test_mandatory_write_without_rule_is_denied_never_allowed() -> None:
    decision = evaluate(_ctx(), Sensitivity.WRITE, (), 900, approval_mandatory=True)
    assert decision.decision == "deny"


def test_smaller_value_rule_below_effective() -> None:
    rule = PolicyRule("r1", "cloud", tool_name="t_tool", approval_ttl_seconds=600)
    decision = evaluate(_ctx(), Sensitivity.PRODUCTION_CHANGE, (rule,), 900)
    assert decision.approval_ttl_seconds == 600
    assert decision.rule_id == "r1"


def test_rule_equal_to_effective_is_kept() -> None:
    rule = PolicyRule("r1", "cloud", tool_name="t_tool", approval_ttl_seconds=900)
    decision = evaluate(_ctx(), Sensitivity.PRODUCTION_CHANGE, (rule,), 900)
    assert (decision.decision, decision.approval_ttl_seconds) == ("require_approval", 900)


def test_home_rule_600_against_effective_300_is_quarantined() -> None:
    rule = PolicyRule("r1", "home", tool_name="t_tool", approval_ttl_seconds=600)
    decision = evaluate(_ctx("home"), Sensitivity.DEVICE_ACTUATION, (rule,), 300)
    assert (decision.decision, decision.reason_code) == ("deny", "approval_ttl_mismatch")


def test_cloud_rule_600_against_effective_900_is_kept_with_600() -> None:
    rule = PolicyRule("r1", "cloud", tool_name="t_tool", approval_ttl_seconds=600)
    decision = evaluate(_ctx("cloud"), Sensitivity.DESTRUCTIVE, (rule,), 900)
    assert (decision.decision, decision.approval_ttl_seconds) == ("require_approval", 600)


def test_quarantined_rule_does_not_block_another_valid_rule() -> None:
    bad = PolicyRule("a", "cloud", tool_name="t_tool", approval_ttl_seconds=900)
    good = PolicyRule("b", "cloud", tool_name="t_tool", approval_ttl_seconds=300)
    decision = evaluate(_ctx(), Sensitivity.DESTRUCTIVE, (bad, good), 600)
    assert (decision.rule_id, decision.approval_ttl_seconds) == ("b", 300)


def test_allow_self_approval_flag_is_returned() -> None:
    rule = PolicyRule("r1", "cloud", tool_name="t_tool", allow_self_approval=True)
    assert evaluate(_ctx(), Sensitivity.DESTRUCTIVE, (rule,), 900).allow_self_approval is True
    rule = PolicyRule("r1", "cloud", tool_name="t_tool")
    assert evaluate(_ctx(), Sensitivity.DESTRUCTIVE, (rule,), 900).allow_self_approval is False


def test_rule_for_other_app_and_other_tool_does_not_match() -> None:
    rules = (
        PolicyRule("r1", "home", tool_name="t_tool"),
        PolicyRule("r2", "cloud", tool_name="other_tool"),
    )
    assert evaluate(_ctx(), Sensitivity.WRITE, rules, 900).reason_code == "no_matching_rule"


def test_resource_pattern_and_operation_are_enforced() -> None:
    rules = (
        PolicyRule("r1", "cloud", tool_name="t_tool", resource_pattern="repo/*", operation="run"),
    )
    assert evaluate(_ctx(), Sensitivity.WRITE, rules, 900).decision == "allow"
    narrow = (PolicyRule("r1", "cloud", tool_name="t_tool", operation="delete"),)
    assert evaluate(_ctx(), Sensitivity.WRITE, narrow, 900).decision == "deny"


def test_contexts_differing_only_in_actor_issuer_get_distinct_persisted_context() -> None:
    rules = _Rules(PolicyRule("r1", "cloud", tool_name="t_tool"))
    sink = _Sink()
    svc = _service(rules, sink)
    first = svc.evaluate(_ctx(issuer="a"), _tool(Sensitivity.WRITE), frozenset({"p.read"}), "c1")
    second = svc.evaluate(_ctx(issuer="b"), _tool(Sensitivity.WRITE), frozenset({"p.read"}), "c2")
    assert first == second
    assert sink.rows[0]["context"] != sink.rows[1]["context"]
    assert {row["context"]["actor_issuer"] for row in sink.rows} == {"a", "b"}  # type: ignore[index]
    assert all(row["context"]["actor_subject"] == "alice" for row in sink.rows)  # type: ignore[index]


def test_evaluation_is_deterministic() -> None:
    rules = (PolicyRule("r2", "cloud"), PolicyRule("r1", "cloud", approval_ttl_seconds=300))
    one = evaluate(_ctx(), Sensitivity.DESTRUCTIVE, rules, 900)
    two = evaluate(_ctx(), Sensitivity.DESTRUCTIVE, tuple(reversed(rules)), 900)
    assert one == two


def test_service_persists_decision_with_correlation_id_and_version() -> None:
    sink = _Sink()
    svc = _service(_Rules(), sink)
    decision = svc.evaluate(_ctx(), _tool(Sensitivity.WRITE), frozenset(), "corr-9")
    assert decision.decision == "deny"
    assert sink.rows == [
        {
            "context": _ctx().model_dump(mode="json"),
            "decision": "deny",
            "reason": "no_matching_rule",
            "version": "1",
            "corr": "corr-9",
        }
    ]


def test_service_returns_no_decision_when_persistence_fails() -> None:
    svc = _service(_Rules(PolicyRule("r1", "cloud")), _Sink(fail=True))
    with pytest.raises(RuntimeError):
        svc.evaluate(_ctx(), _tool(Sensitivity.WRITE), frozenset(), "c")


def test_service_rejects_foreign_tenant_app_and_tool_without_persisting() -> None:
    sink = _Sink()
    svc = _service(_Rules(PolicyRule("r1", "cloud")), sink)
    with pytest.raises(ScopeViolationError):
        svc.evaluate(_ctx(tenant=uuid4()), _tool(Sensitivity.WRITE), frozenset(), "c")
    with pytest.raises(ScopeViolationError):
        svc.evaluate(_ctx(app_id="home"), _tool(Sensitivity.WRITE), frozenset(), "c")
    with pytest.raises(ScopeViolationError):
        svc.evaluate(_ctx(tool="other"), _tool(Sensitivity.WRITE), frozenset(), "c")
    assert sink.rows == []


def test_service_uses_per_app_effective_ttl_and_logs_quarantine(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = {"ZOGO_APPROVAL_TTL_SECONDS_HOME": "300"}
    rules = _Rules(PolicyRule("r-home", "home", tool_name="t_tool", approval_ttl_seconds=600))
    sink = _Sink()
    with caplog.at_level(logging.ERROR):
        home = _service(rules, sink, app="home", environ=env).evaluate(
            _ctx("home"), _tool(Sensitivity.DEVICE_ACTUATION), frozenset(), "c"
        )
    assert home.reason_code == "approval_ttl_mismatch"
    assert "rule=r-home" in caplog.text and "effective_ttl=300" in caplog.text
    cloud_rules = _Rules(
        PolicyRule("r-cloud", "cloud", tool_name="t_tool", approval_ttl_seconds=600)
    )
    cloud = _service(cloud_rules, sink, environ=env).evaluate(
        _ctx("cloud"), _tool(Sensitivity.DEVICE_ACTUATION), frozenset(), "c"
    )
    assert (cloud.decision, cloud.approval_ttl_seconds) == ("require_approval", 600)


def test_tenant_app_and_role_come_only_from_context_not_resource_text() -> None:
    ctx = _ctx().model_copy(update={"resource": "tenant_id=other app_id=home role=owner"})
    rules = (PolicyRule("r1", "cloud", tool_name="t_tool", resource_pattern="repo/*"),)
    assert evaluate(ctx, Sensitivity.WRITE, rules, 900).decision == "deny"
    viewer = _ctx(role="viewer").model_copy(update={"operation": "role=owner"})
    assert evaluate(viewer, Sensitivity.WRITE, (PolicyRule("r1", "cloud"),), 900).reason_code == (
        "role_insufficient"
    )


@pytest.mark.parametrize(
    "definition",
    [
        {"effect": "deny", "tool_name": "t"},
        {"effect": "allow"},
        {"effect": "allow", "tool_name": "t", "allow_self_approval": "yes"},
        "not a mapping",
    ],
)
def test_malformed_stored_rules_are_ignored(definition: object) -> None:
    assert parse_rule(uuid4(), "cloud", 900, definition) is None


def test_stored_rule_with_out_of_range_ttl_is_ignored_and_valid_rule_parses() -> None:
    assert parse_rule(uuid4(), "cloud", 59, {"effect": "allow", "tool_name": "t"}) is None
    rule = parse_rule(uuid4(), "cloud", 300, {"effect": "allow", "tool_name": "t"})
    assert rule is not None and rule.allow_self_approval is False
