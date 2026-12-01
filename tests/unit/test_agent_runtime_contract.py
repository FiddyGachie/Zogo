"""Executable acceptance checks for agent-runtime least privilege and truthfulness."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from agent_runtime.schemas.request_result import RuntimeContext
from agent_runtime.tools.broker import ToolBroker
from agent_runtime.tools.registry import ToolRegistry
from mission_core.domain.models import Sensitivity, ToolRegistration
from mission_core.registry.tools import ToolRegistry as MissionToolRegistry


class _Cfg:
    tool_allowlist: frozenset[object]
    permission_scope: frozenset[str]

    def __init__(self) -> None:
        class Ref:
            name = "read_source"
            version = "1.0.0"

        self.tool_allowlist = frozenset({Ref()})
        self.permission_scope = frozenset({"repo.read"})


class _PolicyAllow:
    async def authorize(self, context: dict[str, object]) -> object:
        class Decision:
            decision = "allow"

        return Decision()


class _CountingReadAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, context: object, payload: dict[str, object]) -> object:
        self.calls += 1
        from agent_runtime.tools.invoker_ports import ToolOutcome, ToolResult

        return ToolResult(
            outcome=ToolOutcome.COMPLETED,
            provider_call_made=False,
            output={"source": "ok"},
        )


def test_z005_denied_tool_is_never_executed_and_is_not_completed() -> None:
    registry = ToolRegistry()
    adapter = _CountingReadAdapter()
    registration = ToolRegistration(
        name="read_source",
        version="1.0.0",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={"type": "object", "properties": {}, "additionalProperties": True},
        permissions=frozenset({"repo.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="Read one repository source.",
    )
    registry.register(registration, adapter)
    ctx = RuntimeContext(
        tenant_id=uuid4(),
        app_id="cloud",
        mission_id=uuid4(),
        task_id=uuid4(),
        actor_issuer="zogo-local",
        actor_subject="alice",
        actor_role="owner",
        correlation_id="corr-z005",
        granted_permissions=frozenset({"repo.read"}),
    )
    broker = ToolBroker(cfg=_Cfg(), ctx=ctx, registry=registry, policy=_PolicyAllow())
    result = asyncio.run(broker.call("shell", "1.0.0", {}))
    assert result.payload == {"error": "tool_not_permitted"}
    assert adapter.calls == 0
    assert broker.invocations[-1]["status"] == "denied"
    assert broker.invocations[-1]["error_code"] == "tool_not_permitted"


def test_z005_allowlisted_read_executes_and_reports_output() -> None:
    registry = ToolRegistry()
    adapter = _CountingReadAdapter()
    registration = ToolRegistration(
        name="read_source",
        version="1.0.0",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={"type": "object", "properties": {}, "additionalProperties": True},
        permissions=frozenset({"repo.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="Read one repository source.",
    )
    registry.register(registration, adapter)
    ctx = RuntimeContext(
        tenant_id=uuid4(),
        app_id="cloud",
        mission_id=uuid4(),
        task_id=uuid4(),
        actor_issuer="zogo-local",
        actor_subject="alice",
        actor_role="owner",
        correlation_id="corr-z005-read",
        granted_permissions=frozenset({"repo.read"}),
    )
    broker = ToolBroker(cfg=_Cfg(), ctx=ctx, registry=registry, policy=_PolicyAllow())
    result = asyncio.run(broker.call("read_source", "1.0.0", {}))
    assert result.status == "ok"
    assert result.payload == {"source": "ok"}
    assert adapter.calls == 1


class _MissionReadAdapter(_CountingReadAdapter):
    """Satisfies the mission-core ``ToolAdapter`` (``describe_target``) as well."""

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo/x", "read"


def test_broker_runs_a_tool_through_the_real_mission_core_registry() -> None:
    registry = MissionToolRegistry()  # resolve(): registration, resolve_adapter(): adapter
    adapter = _MissionReadAdapter()
    registry.register(
        ToolRegistration(
            name="read_source",
            version="1.0.0",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            output_schema={"type": "object", "properties": {}, "additionalProperties": True},
            permissions=frozenset({"repo.read"}),
            sensitivity=Sensitivity.READ,
            idempotent_safe=True,
            description="Read one repository source.",
        ),
        adapter,  # type: ignore[arg-type]
    )
    ctx = RuntimeContext(
        tenant_id=uuid4(),
        app_id="cloud",
        mission_id=uuid4(),
        task_id=uuid4(),
        actor_issuer="zogo-local",
        actor_subject="alice",
        actor_role="owner",
        correlation_id="corr-real-registry",
        granted_permissions=frozenset({"repo.read"}),
    )
    broker = ToolBroker(cfg=_Cfg(), ctx=ctx, registry=registry, policy=_PolicyAllow())

    declared = broker.exposed_declarations()
    result = asyncio.run(broker.call("read_source", "1.0.0", {}))
    unknown = asyncio.run(broker.call("read_source", "9.9.9", {}))

    assert [d["name"] for d in declared] == ["read_source"]
    assert (result.status, result.payload) == ("ok", {"source": "ok"})
    assert adapter.calls == 1
    assert unknown.payload == {"error": "tool_not_permitted"}
