"""Production wiring of the mission worker (task 6.4): leased sinks, policy and ActionExecutor.

Fakes only: no database, no .env. A fake ``opener`` stands in for ``FencedTx`` so the tests show
that every sink call goes through exactly one fenced transaction and that the claimed dispatch is
the one the opener was built for.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.schemas.request_result import AgentRequest
from mission_core.domain.models import ActionContext, Sensitivity, ToolRegistration
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.services.action_executor import ActionExecutor, InvokerActionDelegate
from mission_core.services.fenced_tx import DispatchFencedTxProvider
from zogo_observability import Redactor
from zogo_worker import production
from zogo_worker.assembler import SqlRunnerAssembler
from zogo_worker.main import default_assembler_factory
from zogo_worker.production import (
    LeasedEventSink,
    LeasedInvocationSink,
    LeasedPolicy,
    UnconfiguredRuntime,
    build_shared_services,
)

TENANT = uuid4()
APP = "cloud"
SETTINGS: Any = SimpleNamespace(approval_ttl_seconds=900)


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def first(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[tuple[Any, ...]]:
        return self._rows

    def scalar_one(self) -> Any:
        return self._rows[0][0]


class _Session:
    """Records statements. The SELECTs the repositories need answer with one plausible row."""

    def __init__(self, correlation: str | None = "corr-9") -> None:
        self.statements: list[tuple[str, dict[str, Any]]] = []
        self._correlation = correlation

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(statement)
        self.statements.append((sql, dict(params or {})))
        if "FROM platform.policy_rule" in sql:
            return _Result([])
        if "SELECT correlation_id FROM platform.mission" in sql:
            return _Result([] if self._correlation is None else [(self._correlation,)])
        if "MAX(sequence)" in sql:
            return _Result([(1,)])
        return _Result([(1,)])

    def inserted(self, table: str) -> list[dict[str, Any]]:
        return [p for s, p in self.statements if f"INSERT INTO platform.{table}" in s]


class _Opener:
    """Counts transactions, like ``FencedTx.begin`` would open them (one per call)."""

    def __init__(self) -> None:
        self.sessions: list[_Session] = []

    @contextmanager
    def __call__(self) -> Iterator[_Session]:
        session = _Session()
        self.sessions.append(session)
        yield session


def _claim() -> DispatchClaim:
    return DispatchClaim(str(uuid4()), str(uuid4()), str(TENANT), APP, 2, "w1", None)


def _registry() -> tuple[ToolRegistry, ToolRegistration]:
    class Adapter:
        def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
            return "repo", "read"

    registration = ToolRegistration(
        name="cloud_repo_read",
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=frozenset({"cloud.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="read",
    )
    registry = ToolRegistry()
    registry.register(registration, Adapter())  # type: ignore[arg-type]
    return registry, registration


def _context(mission_id: UUID) -> ActionContext:
    return ActionContext(
        tenant_id=TENANT,
        app_id=APP,
        actor_issuer="iss",
        actor_subject="sub",
        actor_role="member",
        mission_id=mission_id,
        tool_name="cloud_repo_read",
        tool_version="1",
        resource="repo",
        operation="read",
    )


# ------------------------------------------------------------------ sinks


def test_invocation_sink_writes_one_row_in_one_fenced_transaction() -> None:
    opener = _Opener()
    mission = uuid4()
    LeasedInvocationSink(opener, TENANT, APP).insert(  # type: ignore[arg-type]
        mission, None, {"tool_name": "cloud_repo_read", "status": "completed"}
    )
    assert len(opener.sessions) == 1
    (row,) = opener.sessions[0].inserted("tool_invocation")
    assert row["tenant_id"] == TENANT and row["app_id"] == APP and row["mission_id"] == mission


def test_event_sink_appends_a_system_event_in_one_fenced_transaction() -> None:
    opener = _Opener()
    LeasedEventSink(
        opener,  # type: ignore[arg-type]
        TENANT,
        APP,
        actor_subject="w1",
        redactor=Redactor(),
    ).append(uuid4(), "tool_called", "corr-1", {"tool": "cloud_repo_read"})
    assert len(opener.sessions) == 1
    (row,) = opener.sessions[0].inserted("mission_event")
    assert row["actor"] == "w1" and row["actor_kind"] == "system"
    assert row["correlation_id"] == "corr-1" and row["tenant_id"] == TENANT


def test_runtime_event_sink_writes_an_agent_runtime_event_with_the_system_issuer() -> None:
    import asyncio

    opener = _Opener()
    mission = uuid4()
    sink = LeasedEventSink(
        opener,  # type: ignore[arg-type]
        TENANT,
        APP,
        actor_subject="w1",
        redactor=Redactor(),
    ).for_runtime(mission, "corr-2")
    asyncio.run(sink.append("tool_denied", {"tool_name": "x"}))  # agent-runtime EventSink shape
    assert len(opener.sessions) == 1
    (row,) = opener.sessions[0].inserted("mission_event")
    assert row["actor_issuer"] == "zogo-system" and row["actor"] == "w1"
    assert row["actor_kind"] == "agent_runtime" and row["correlation_id"] == "corr-2"


def test_policy_decide_stores_the_decision_in_the_same_transaction() -> None:
    registry, _ = _registry()
    opener = _Opener()
    policy = LeasedPolicy(
        opener,  # type: ignore[arg-type]
        TENANT,
        APP,
        registry=registry,
        settings=SETTINGS,
        environ={},
    )
    mission = uuid4()
    decision = policy.decide(_context(mission), Sensitivity.READ, False)
    assert decision.decision == "allow"  # a read tool with no stored rule is allowed
    assert len(opener.sessions) == 1
    (stored,) = opener.sessions[0].inserted("policy_decision")
    assert stored["correlation_id"] == "corr-9"  # read from the mission in the same transaction
    assert stored["mission_id"] == mission and stored["decision"] == "allow"


def test_policy_decide_for_an_unregistered_tool_denies_without_a_transaction() -> None:
    opener = _Opener()
    policy = LeasedPolicy(
        opener,  # type: ignore[arg-type]
        TENANT,
        APP,
        registry=ToolRegistry(),
        settings=SETTINGS,
        environ={},
    )
    decision = policy.decide(_context(uuid4()), Sensitivity.READ, False)
    assert decision.decision == "deny" and decision.reason_code == "tool_not_permitted"
    assert opener.sessions == []


def test_policy_evaluate_refuses_a_context_for_another_tenant() -> None:
    from mission_core.domain.models import ScopeViolationError

    registry, registration = _registry()
    policy = LeasedPolicy(
        _Opener(),  # type: ignore[arg-type]
        uuid4(),
        APP,
        registry=registry,
        settings=SETTINGS,
        environ={},
    )
    with pytest.raises(ScopeViolationError):
        policy.evaluate(_context(uuid4()), registration, frozenset({"cloud.read"}), "c")


# ------------------------------------------------------------------ assembly


class _Engines:
    def for_app(self, app_id: str) -> object:
        return object()


def _assembler() -> SqlRunnerAssembler:
    services = build_shared_services(SETTINGS, owner="w1", environ={})
    return SqlRunnerAssembler(_Engines(), services, "w1")  # type: ignore[arg-type]


def test_default_wiring_uses_the_action_executor_for_runner_and_invoker() -> None:
    wiring = _assembler().for_claim(_claim(), lambda: False)
    executor = wiring.runner.executor
    assert isinstance(executor, ActionExecutor)
    invoker = wiring.runner.invoker
    delegate = invoker._write_delegate  # type: ignore[union-attr]  # noqa: SLF001
    assert isinstance(delegate, InvokerActionDelegate)
    assert delegate._executor is executor  # noqa: SLF001
    assert executor._fenced is wiring.fenced  # noqa: SLF001


def test_default_wiring_keeps_one_fenced_provider_per_claim() -> None:
    first = _assembler().for_claim(_claim(), lambda: False)
    second = _assembler().for_claim(_claim(), lambda: False)
    provider = first.fenced
    assert isinstance(provider, DispatchFencedTxProvider)
    assert first.runner.invoker.fenced is provider  # type: ignore[union-attr]
    assert first.broker_deps.fenced is provider
    assert first.runner.fenced is provider
    assert first.runner.executor._fenced is provider  # type: ignore[union-attr]  # noqa: SLF001
    assert second.fenced is not provider


def test_default_services_register_nothing_and_the_runtime_fails_closed() -> None:
    services = build_shared_services(SETTINGS, owner="w1", environ={})
    assert services.registry.registrations() == ()
    assert services.mission_types == {}
    runtime = services.runtime_for(None)  # type: ignore[arg-type]
    assert isinstance(runtime, UnconfiguredRuntime)
    import asyncio

    with pytest.raises(RuntimeError, match="agent_runtime_unconfigured"):
        asyncio.run(runtime.execute(None))  # type: ignore[arg-type]
    assert AgentRequest is not None


def test_default_assembler_factory_builds_from_the_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_default_assembler(engines: Any, settings: Any, owner: str, **kw: Any) -> str:
        seen.update(engines=engines, settings=settings, owner=owner, **kw)
        return "assembler"

    import zogo_worker.main as main_module

    monkeypatch.setattr(main_module, "default_assembler", fake_default_assembler)
    runtime = SimpleNamespace(
        engines="E",
        settings="S",
        policy_startup=SimpleNamespace(quarantined_rules=frozenset({"r1"})),
    )
    built: Any = default_assembler_factory(runtime)  # type: ignore[arg-type]
    assert built == "assembler"
    assert seen["engines"] == "E" and seen["settings"] == "S"
    assert seen["owner"] == production.default_owner()
    assert seen["quarantined_rules"] == frozenset({"r1"})


def test_the_console_entry_passes_the_default_assembler_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zogo_worker.main as main_module

    captured: dict[str, Any] = {}

    def fake_main(**kwargs: Any) -> int:
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(main_module, "main", fake_main)
    monkeypatch.setattr(main_module, "configure_logging", lambda: None)
    with pytest.raises(SystemExit) as info:
        main_module.run(["--once"])
    assert info.value.code == 0
    assert captured["assembler_factory"] is default_assembler_factory
    assert captured["once"] is True
