"""ToolRegistry registration rules and ToolInvoker rejection paths (R10, R25, R27)."""

from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
    ToolRegistrationError,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.services.tool_invoker import (
    InvocationScope,
    ToolCallResult,
    ToolInvoker,
)
from pydantic import ValidationError
from zogo_cloud.manifest import cloud_tool_registrations

ROOT = Path(__file__).resolve().parents[2]
NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
OBJ: dict[str, object] = {
    "type": "object",
    "properties": {"q": {"type": "string"}},
    "required": ["q"],
    "additionalProperties": False,
}
OUT: dict[str, object] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
}


def _reg(name: str = "cloud_repo_read", **overrides: Any) -> ToolRegistration:
    fields: dict[str, Any] = {
        "name": name,
        "version": "1",
        "input_schema": OBJ,
        "output_schema": OUT,
        "permissions": frozenset({"cloud.read"}),
        "sensitivity": Sensitivity.READ,
        "idempotent_safe": True,
        "description": "Read a repository",
    }
    fields.update(overrides)
    return ToolRegistration(**fields)


class FakeAdapter:
    name = "cloud_repo_read"
    version = "1"
    permissions = frozenset({"cloud.read"})

    def __init__(
        self,
        output: dict[str, Any] | None = None,
        delay: float = 0,
        outcome: ToolOutcome = ToolOutcome.COMPLETED,
    ) -> None:
        self.calls = 0
        self.contexts: list[ToolContext] = []
        self._output = {"ok": True} if output is None else output
        self._delay = delay
        self._outcome = outcome

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.calls += 1
        self.contexts.append(context)
        if self._delay:
            await asyncio.sleep(self._delay)
        return ToolResult(outcome=self._outcome, provider_call_made=False, output=self._output)


class NoDescribe:
    name = "x"


class FakeInvocations:
    def __init__(self) -> None:
        self.rows: list[dict[str, object]] = []

    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        self.rows.append(row)


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []

    def append(
        self, mission_id: UUID, event_type: str, correlation_id: str, payload: dict[str, object]
    ) -> None:
        self.events.append((event_type, payload))


class FakePolicy:
    def __init__(self, decision: str = "allow") -> None:
        self.decision = decision
        self.seen: list[ActionContext] = []

    def decide(
        self, context: ActionContext, sensitivity: Sensitivity, approval_mandatory: bool
    ) -> PolicyDecision:
        self.seen.append(context)
        return PolicyDecision(
            decision=self.decision,  # type: ignore[arg-type]
            reason_code="fake",
            policy_version=1,
        )


class FakeFenced:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def for_registration(self, registration: object) -> object | None:
        self.asked.append(getattr(registration, "name", ""))
        return object()


class FakeDisabled:
    def is_disabled(self, name: str, version: str) -> bool:
        return True


class FakeDelegate:
    def __init__(self) -> None:
        self.calls = 0

    async def execute(
        self, scope: Any, registration: Any, payload: Any, invocation_id: UUID
    ) -> Any:
        self.calls += 1
        return ToolCallResult("completed", invocation_id, None, {"ok": True})


def _scope(**overrides: Any) -> InvocationScope:
    fields: dict[str, Any] = {
        "tenant_id": uuid4(),
        "app_id": "cloud",
        "mission_id": uuid4(),
        "task_id": uuid4(),
        "agent_run_id": None,
        "actor_issuer": "iss",
        "actor_subject": "alice",
        "actor_role": "member",
        "correlation_id": "corr-1",
        "allowlist": frozenset({("cloud_repo_read", "1")}),
        "granted_permissions": frozenset({"cloud.read"}),
    }
    fields.update(overrides)
    return InvocationScope(**fields)


class Rig:
    def __init__(self, registration: ToolRegistration | None = None, **adapter_kw: Any) -> None:
        self.registry = ToolRegistry()
        self.adapter = FakeAdapter(**adapter_kw)
        self.registry.register(registration or _reg(), self.adapter)
        self.invocations = FakeInvocations()
        self.events = FakeEvents()
        self.policy = FakePolicy()
        self.fenced = FakeFenced()

    def invoker(self, **kw: Any) -> ToolInvoker:
        return ToolInvoker(
            self.registry, self.invocations, self.events, self.policy, self.fenced, **kw
        )

    def call(
        self,
        payload: dict[str, object] | None = None,
        scope: InvocationScope | None = None,
        **kw: Any,
    ) -> ToolCallResult:
        return asyncio.run(
            self.invoker(**kw).call(
                scope or _scope(),
                "cloud_repo_read",
                "1",
                {"q": "x"} if payload is None else payload,
            )
        )


# ---- registry -------------------------------------------------------------------------


def test_registry_accepts_valid_and_resolves_only_registered() -> None:
    rig = Rig()
    assert rig.registry.resolve("cloud_repo_read", "1") is not None
    assert rig.registry.resolve("cloud_repo_read", "2") is None
    assert rig.registry.resolve_adapter("nope", "1") is None


@pytest.mark.parametrize("name", ["a b", "a.b", "x" * 65])
def test_registry_rejects_bad_names(name: str) -> None:
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(name), FakeAdapter())


def test_registry_rejects_adapter_without_describe_target() -> None:
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(), NoDescribe())  # type: ignore[arg-type]


def test_registry_rejects_duplicate_empty_permissions_and_unsafe_read() -> None:
    registry = ToolRegistry()
    registry.register(_reg(), FakeAdapter())
    with pytest.raises(ToolRegistrationError):
        registry.register(_reg(), FakeAdapter())
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(permissions=frozenset()), FakeAdapter())
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(idempotent_safe=False), FakeAdapter())


@pytest.mark.parametrize("perm", ["shell", "filesystem", "network_unrestricted"])
def test_registry_rejects_prohibited_permissions(perm: str) -> None:
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(permissions=frozenset({perm})), FakeAdapter())


def test_registry_allows_dotted_permission_names() -> None:
    ToolRegistry().register(_reg(permissions=frozenset({"cloud.issue.write"})), FakeAdapter())


@pytest.mark.parametrize(
    ("kwargs"),
    [
        {"name": ""},
        {"description": ""},
        {"description": "x" * 501},
        {"timeout_seconds": 0},
        {"timeout_seconds": 601},
        {"unknown_field": 1},
    ],
)
def test_registration_model_rejects_bad_fields(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _reg(**kwargs)


def test_registration_accepts_boundary_values() -> None:
    _reg(description="x", timeout_seconds=1)
    _reg(description="x" * 500, timeout_seconds=600)


@pytest.mark.parametrize(
    "schema", ["platform", "information_schema", "pg_catalog", "Bad", "1a", ""]
)
def test_registry_rejects_bad_db_writing_schema(schema: str) -> None:
    reg = _reg(db_writing=True, db_writing_schema=schema)
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(reg, FakeAdapter())


def test_registry_accepts_valid_db_writing_schema_and_requires_flag() -> None:
    ToolRegistry().register(_reg(db_writing=True, db_writing_schema="cloud"), FakeAdapter())
    with pytest.raises(ToolRegistrationError):
        ToolRegistry().register(_reg(db_writing_schema="cloud"), FakeAdapter())


def _bad_tool_names(names: list[str]) -> list[str]:
    return [n for n in names if not NAME_RE.fullmatch(n) or "." in n]


def test_fixture_lint_fails_on_dotted_tool_name_and_cloud_names_pass() -> None:
    names = [r.name for r in cloud_tool_registrations()]
    assert _bad_tool_names([*names, "cloud_issue_create", "home_valve_close"]) == []
    assert _bad_tool_names(["cloud.issue.create"]) == ["cloud.issue.create"]


def test_no_registered_test_tool_has_prohibited_permission() -> None:
    for reg in cloud_tool_registrations():
        assert not reg.permissions & {"shell", "filesystem", "network_unrestricted"}


@pytest.mark.parametrize(
    "path",
    [
        "skeleton/packages/mission-core/mission_core/registry/tools.py",
        "skeleton/packages/mission-core/mission_core/services/tool_invoker.py",
    ],
)
def test_no_dynamic_code_loading(path: str) -> None:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                assert func.id not in {"eval", "exec", "__import__"}
            if isinstance(func, ast.Attribute):
                assert func.attr != "import_module"


# ---- invoker --------------------------------------------------------------------------


def test_happy_path_records_completed_invocation() -> None:
    rig = Rig()
    result = rig.call()
    assert result.status == "completed"
    assert result.output == {"ok": True}
    row = rig.invocations.rows[0]
    assert row["status"] == "completed"
    assert row["correlation_id"] == "corr-1"
    assert re.fullmatch(r"[0-9a-f]{64}", str(row["input_hash"]))
    assert row["tool_name"] == "cloud_repo_read"
    assert rig.events.events == []
    assert rig.adapter.contexts[0].fenced_tx_factory is None


def test_tool_not_in_allowlist_is_denied_without_execution() -> None:
    rig = Rig()
    result = rig.call(scope=_scope(allowlist=frozenset()))
    assert result.status == "denied"
    assert result.error_code == "tool_not_permitted"
    assert rig.adapter.calls == 0
    assert rig.events.events[0][0] == "tool_denied"
    assert rig.invocations.rows[0]["error_code"] == "tool_not_permitted"


def test_unregistered_tool_is_denied() -> None:
    rig = Rig()
    result = asyncio.run(rig.invoker().call(_scope(), "cloud_other", "1", {"q": "x"}))
    assert (result.status, result.error_code) == ("denied", "tool_not_permitted")


def test_missing_permission_is_denied_without_execution() -> None:
    rig = Rig()
    result = rig.call(scope=_scope(granted_permissions=frozenset()))
    assert result.error_code == "tool_not_permitted"
    assert rig.adapter.calls == 0
    assert rig.events.events[0][0] == "tool_denied"


def test_disabled_tool_is_denied() -> None:
    rig = Rig()
    result = rig.call(disabled=FakeDisabled())
    assert result.error_code == "tool_disabled_selfcheck"
    assert rig.adapter.calls == 0


@pytest.mark.parametrize("payload", [{}, {"q": 1}, {"q": "x", "extra": 1}, {"q": 1.5}])
def test_invalid_input_fails_without_execution(payload: dict[str, object]) -> None:
    rig = Rig()
    result = rig.call(payload=payload)
    assert (result.status, result.error_code) == ("failed", "tool_input_invalid")
    assert rig.adapter.calls == 0
    assert rig.policy.seen == []


def test_float_parameter_maps_to_input_invalid() -> None:
    rig = Rig(_reg(input_schema={"type": "object"}))
    result = rig.call(payload={"v": 0.5})
    assert result.error_code == "tool_input_invalid"
    assert rig.adapter.calls == 0


def test_invalid_output_is_discarded() -> None:
    rig = Rig(output={"ok": "yes"})
    result = rig.call()
    assert (result.status, result.error_code) == ("failed", "tool_output_invalid")
    assert result.output is None
    assert rig.invocations.rows[0]["result_ref"] is None


def test_read_tool_timeout_records_tool_timeout() -> None:
    rig = Rig(_reg(timeout_seconds=1), delay=5)
    result = asyncio.run(
        asyncio.wait_for(
            rig.invoker().call(_scope(), "cloud_repo_read", "1", {"q": "x"}), timeout=10
        )
    )
    assert (result.status, result.error_code) == ("failed", "tool_timeout")
    assert rig.invocations.rows[0]["error_code"] == "tool_timeout"


def test_non_completed_outcome_fails() -> None:
    rig = Rig(outcome=ToolOutcome.UNKNOWN)
    result = rig.call()
    assert (result.status, result.error_code) == ("failed", "tool_execution_failed")


@pytest.mark.parametrize("decision", ["deny", "require_approval"])
def test_policy_not_allow_denies_without_execution(decision: str) -> None:
    rig = Rig()
    rig.policy.decision = decision
    result = rig.call()
    assert (result.status, result.error_code) == ("denied", "tool_policy_denied")
    assert rig.adapter.calls == 0
    assert rig.events.events[0][0] == "tool_denied"


def test_policy_context_comes_from_scope_only() -> None:
    rig = Rig()
    scope = _scope()
    rig.call(scope=scope)
    seen = rig.policy.seen[0]
    assert seen.tenant_id == scope.tenant_id
    assert seen.app_id == "cloud"
    assert (seen.resource, seen.operation) == ("repo", "read")


def test_approval_mandatory_read_tool_never_executes_directly() -> None:
    rig = Rig(_reg(approval_mandatory=True))
    rig.policy.decision = "require_approval"
    result = rig.call()
    assert result.status == "denied"
    assert rig.adapter.calls == 0


def test_write_tool_without_delegate_is_denied_and_with_delegate_never_hits_adapter() -> None:
    reg = _reg(
        sensitivity=Sensitivity.WRITE, idempotent_safe=False, permissions=frozenset({"cloud.read"})
    )
    rig = Rig(reg)
    denied = rig.call()
    assert denied.error_code == "tool_write_requires_executor"
    assert rig.adapter.calls == 0
    delegate = FakeDelegate()
    ok = rig.call(write_delegate=delegate)
    assert ok.status == "completed"
    assert delegate.calls == 1
    assert rig.adapter.calls == 0


def test_fenced_factory_only_for_db_writing_registration() -> None:
    rig = Rig(_reg(db_writing=True, db_writing_schema="cloud"))
    rig.call()
    assert rig.fenced.asked == ["cloud_repo_read"]
    assert rig.adapter.contexts[0].fenced_tx_factory is not None
    plain = Rig()
    plain.call()
    assert plain.fenced.asked == []


def test_redacted_summary_hides_secrets_and_is_bounded() -> None:
    rig = Rig(_reg(input_schema={"type": "object"}))
    rig.call(payload={"password": "hunter2hunter2", "note": "a" * 5000})
    summary = str(rig.invocations.rows[0]["redacted_input_summary"])
    assert "hunter2" not in summary
    assert len(summary) <= 1024
