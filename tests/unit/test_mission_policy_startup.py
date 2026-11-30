"""Startup policy self-checks (R25, R11.12 to R11.15) with fakes only."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import uuid4

import pytest
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from policy.evaluator import PolicyRule, evaluate
from policy.policy_startup import StartupCheckReport, policy_startup_checks
from policy.service import PolicyService


@dataclass(frozen=True)
class _Settings:
    approval_ttl_seconds: int = 900


class _Adapter:
    name = "t_tool"
    version = "1"
    permissions = frozenset({"p.write"})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "r", "op"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        return ToolResult(outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={})


class _Rules:
    def __init__(self, *rules: PolicyRule) -> None:
        self._rules = rules

    def load_all_rules(self) -> Sequence[PolicyRule]:
        return self._rules

    def load_rules(self) -> Sequence[PolicyRule]:
        return self._rules


class _Sink:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str]] = []

    def insert_decision(self, *args: object) -> None:
        self.rows.append((str(args[3]), str(args[4])))


def _tool(
    name: str = "t_tool",
    sensitivity: Sensitivity = Sensitivity.PRODUCTION_CHANGE,
    *,
    approval_mandatory: bool = False,
) -> ToolRegistration:
    return ToolRegistration(
        name=name,
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=frozenset({"p.write"}),
        sensitivity=sensitivity,
        idempotent_safe=sensitivity is Sensitivity.READ,
        description="d",
        approval_mandatory=approval_mandatory,
    )


def _registry(*tools: ToolRegistration) -> ToolRegistry:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool, _Adapter())
    return registry


def _ignoring_evaluator(*args: object, **kwargs: object) -> PolicyDecision:
    kwargs["approval_mandatory"] = False  # double that ignores approval_mandatory
    return evaluate(*args, **kwargs)  # type: ignore[arg-type]


def test_honouring_evaluator_disables_nothing() -> None:
    registry = _registry(_tool(approval_mandatory=True))
    report = policy_startup_checks(registry, _Rules(), _Settings(), environ={})
    assert report.disabled_tools == frozenset()


def test_evaluator_ignoring_mandatory_disables_read_tool(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = _registry(
        _tool("t_read", Sensitivity.READ, approval_mandatory=True),
        _tool("t_other", Sensitivity.READ),
    )
    allow = {"mt": frozenset({("t_read", "1")}), "other": frozenset({("t_other", "1")})}
    with caplog.at_level(logging.ERROR):
        report = policy_startup_checks(
            registry,
            _Rules(),
            _Settings(),
            mission_type_allowlists=allow,
            evaluator=_ignoring_evaluator,
            environ={},
        )
    assert report.disabled_tools == frozenset({("t_read", "1")})
    assert report.is_disabled("t_read", "1") and not report.is_disabled("t_other", "1")
    assert not report.is_mission_type_available("mt")
    assert report.is_mission_type_available("other")
    assert report.is_mission_type_available("unknown")
    assert "tool=t_read" in caplog.text and "mission_types=mt" in caplog.text


def test_rule_above_ceiling_quarantined_and_below_kept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    above = PolicyRule("above", "cloud", tool_name="t_tool", approval_ttl_seconds=901)
    below = PolicyRule("below", "cloud", tool_name="t_tool", approval_ttl_seconds=600)
    equal = PolicyRule("equal", "cloud", tool_name="t_tool", approval_ttl_seconds=900)
    with caplog.at_level(logging.ERROR):
        report = policy_startup_checks(
            _registry(_tool()), _Rules(above, below, equal), _Settings(), environ={}
        )
    assert report.quarantined_rules == frozenset({"above"})
    assert "rule=above" in caplog.text and "stored_ttl=901" in caplog.text
    assert "effective_ttl=900" in caplog.text and "app=cloud" in caplog.text


def test_home_override_300_with_global_900_quarantines_only_home() -> None:
    home = PolicyRule("h", "home", tool_name="t_tool", approval_ttl_seconds=600)
    cloud = PolicyRule("c", "cloud", tool_name="t_tool", approval_ttl_seconds=600)
    report = policy_startup_checks(
        _registry(_tool()),
        _Rules(home, cloud),
        _Settings(900),
        environ={"ZOGO_APPROVAL_TTL_SECONDS_HOME": "300"},
    )
    assert report.quarantined_rules == frozenset({"h"})


def test_rule_for_plain_write_tool_is_not_ttl_checked() -> None:
    rule = PolicyRule("w", "cloud", tool_name="t_write", approval_ttl_seconds=5000)
    report = policy_startup_checks(
        _registry(_tool("t_write", Sensitivity.WRITE)), _Rules(rule), _Settings(), environ={}
    )
    assert report.quarantined_rules == frozenset()


def _ctx(app_id: str = "cloud") -> ActionContext:
    return ActionContext(
        tenant_id=TENANT,
        app_id=app_id,
        actor_issuer="i",
        actor_subject="s",
        actor_role="member",
        mission_id=uuid4(),
        tool_name="t_tool",
        tool_version="1",
        resource="r",
        operation="op",
    )


TENANT = uuid4()


def _service(rules: _Rules, sink: _Sink, quarantined: frozenset[str]) -> PolicyService:
    return PolicyService(
        TENANT, "cloud", rules, sink, _Settings(), {}, quarantined_rules=quarantined
    )


def test_service_denies_with_mismatch_when_only_match_is_quarantined() -> None:
    sink = _Sink()
    service = _service(_Rules(PolicyRule("q", "cloud", tool_name="t_tool")), sink, frozenset({"q"}))
    decision = service.evaluate(_ctx(), _tool(), frozenset(), "c1")
    assert (decision.decision, decision.reason_code) == ("deny", "approval_ttl_mismatch")
    assert sink.rows == [("deny", "approval_ttl_mismatch")]


def test_service_uses_another_valid_rule_and_returns_self_approval_flag() -> None:
    rules = _Rules(
        PolicyRule("q", "cloud", tool_name="t_tool"),
        PolicyRule("ok", "cloud", tool_name="t_tool", allow_self_approval=False),
    )
    decision = _service(rules, _Sink(), frozenset({"q"})).evaluate(
        _ctx(), _tool(), frozenset(), "c2"
    )
    assert decision.decision == "require_approval"
    assert decision.rule_id == "ok" and decision.allow_self_approval is False


def test_service_without_any_matching_rule_keeps_no_matching_rule() -> None:
    decision = _service(_Rules(), _Sink(), frozenset({"q"})).evaluate(
        _ctx(), _tool(), frozenset(), "c3"
    )
    assert decision.reason_code == "no_matching_rule"


def test_report_defaults_are_available() -> None:
    assert StartupCheckReport().is_mission_type_available("anything")


def test_report_plugs_into_tool_invoker_as_disabled_tools() -> None:
    import asyncio

    from mission_core.services.tool_invoker import InvocationScope, ToolInvoker

    class _Inv:
        rows: list[dict[str, object]] = []

        def insert(self, mission_id: object, run: object, row: dict[str, object]) -> None:
            self.rows.append(row)

    class _Ev:
        def append(self, *args: object) -> None:
            return None

    class _Pol:
        def decide(self, *args: object) -> PolicyDecision:
            raise AssertionError("policy must not be consulted")

    class _Fenced:
        def for_registration(self, registration: object) -> None:
            return None

    registry = _registry(_tool("t_read", Sensitivity.READ, approval_mandatory=True))
    report = StartupCheckReport(disabled_tools=frozenset({("t_read", "1")}))
    inv = _Inv()
    invoker = ToolInvoker(
        registry,
        inv,
        _Ev(),
        _Pol(),
        _Fenced(),
        disabled=report,
    )
    scope = InvocationScope(
        tenant_id=TENANT,
        app_id="cloud",
        mission_id=uuid4(),
        task_id=uuid4(),
        agent_run_id=None,
        actor_issuer="i",
        actor_subject="s",
        actor_role="member",
        correlation_id="c",
        allowlist=frozenset({("t_read", "1")}),
        granted_permissions=frozenset({"p.write"}),
    )
    result = asyncio.run(invoker.call(scope, "t_read", "1", {}))
    assert (result.status, result.error_code) == ("denied", "tool_disabled_selfcheck")
    assert inv.rows[0]["error_code"] == "tool_disabled_selfcheck"


def test_api_answers_503_feature_disabled_for_unavailable_mission_type() -> None:
    from fastapi.testclient import TestClient
    from platform_core.auth import Identity
    from platform_core.permissions import Role
    from platform_core.registry import AppRegistry
    from platform_core.registry.loader import AppLoadResult
    from platform_core.tenant_resolution import Membership
    from zogo_api.main import API_PREFIX, create_app
    from zogo_api.settings import load_settings
    from zogo_home.manifest import get_app_definition

    class _Auth:
        async def authenticate(self, bearer_token: str) -> Identity:
            return Identity(subject=bearer_token, issuer="zogo-local")

    class _Dir:
        def memberships(self, issuer: str, subject: str) -> list[Membership]:
            return [Membership(TENANT, str(TENANT), Role.OWNER)]

        def installed_apps(self, tenant_id: object) -> list[str]:
            return ["home"]

    registry = AppRegistry()
    registry.register_definition(get_app_definition())
    settings = load_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
        }
    )
    report = StartupCheckReport(
        disabled_tools=frozenset({("t_tool", "1")}),
        mission_type_allowlists={"blocked": frozenset({("t_tool", "1")})},
    )
    app = create_app(
        settings,
        auth_adapter=_Auth(),
        directory=_Dir(),
        registry=registry,
        load_result=AppLoadResult(("home",), ()),
        policy_startup=report,
    )
    from datetime import UTC, datetime
    from uuid import uuid4

    from mission_core.domain.models import MissionState
    from mission_core.services.create_ports import CreateResult, StoredMission
    from mission_core.services.mission_catalog import MissionTypeSpec, StaticMissionCatalog

    class _Creator:
        def create(
            self, tenant_id: object, app_id: str, actor: object, cmd: object
        ) -> CreateResult:
            now = datetime(2025, 1, 1, tzinfo=UTC)
            return CreateResult(
                StoredMission(
                    uuid4(), "fine", app_id, MissionState.QUEUED, 1, "h", "corr-0001", now, now
                ),
                False,
            )

    app.state.mission_catalog = StaticMissionCatalog(
        [MissionTypeSpec("home", "blocked"), MissionTypeSpec("home", "fine")]
    )
    app.state.mission_creator = _Creator()
    client = TestClient(app)
    headers = {
        "Authorization": "Bearer owner",
        "X-Zogo-App": "home",
        "Idempotency-Key": "idem-key-0001",
    }
    body = {"objective": "x"}
    blocked = client.post(
        f"{API_PREFIX}/missions", json={**body, "mission_type": "blocked"}, headers=headers
    )
    assert blocked.status_code == 503, blocked.text
    assert blocked.json()["error"]["code"] == "feature_disabled"
    ok = client.post(
        f"{API_PREFIX}/missions", json={**body, "mission_type": "fine"}, headers=headers
    )
    assert ok.status_code == 201, ok.text
