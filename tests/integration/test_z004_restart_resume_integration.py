"""Restart and resume acceptance tests (task 15.1, acceptance Z-004). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role, possibly the Supabase session
pooler). Seed rows, lease expiry and assertions use that role. Every worker and API transaction
runs as ``zogo_app_cloud`` (``SET LOCAL ROLE`` on each ``begin``), so RLS and column grants apply.
Nothing is set at session level and every id is cast (``CAST(:x AS uuid)``).

A worker is "killed" by raising ``_Kill`` (a ``BaseException``) from inside a tool, a provider call
or the planner. No ``except Exception`` in the poller, runner, invoker or executor catches it, so
the process state is exactly what a crash leaves: lease still held, task ``running``, intent
``intended``, nothing released. The lease is then expired in the database (the "fake clock": no
sleeping, deterministic) and a second ``Poller`` reclaims it. Leases are short (3 s, 1 s poll).
The "API process" is a separate engine that is disposed after the mission commit; a new engine
reads the state afterwards.

Missions are created through ``MissionService.create`` (``SqlCreateTx``) and are verified by the
real ``VerificationService`` and ``trg_mission_succeeded_guard``: a local verifier records one
``observed`` evidence item, so ``succeeded`` is reached only through a passed required check.
Provider calls are counted by ``FakeProvider``.

Rows are committed under a random tenant and removed in teardown where the append-only triggers
allow it. ``mission_event`` and ``audit_event`` stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.runtime import FakeRuntime
from agent_runtime.schemas.request_result import AgentRequest, AgentResult
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SqlActionStore, leased_action_store
from mission_core.repositories.create_tx import SqlCreateTx
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.repositories.verification_store import leased_verification_store
from mission_core.services.action_executor import (
    ActionExecutor,
    FakeProvider,
    ProviderOperation,
    ProviderResponse,
)
from mission_core.services.create_ports import CreateActor, CreateCommand, CreateTx
from mission_core.services.fenced_tx import DispatchFencedTxProvider
from mission_core.services.mission_service import MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.runner_ports import (
    ActionExecutorPort,
    MissionTypeConfig,
    RunnerSettings,
    VerifierPort,
)
from mission_core.services.verification_engine import (
    RuleSpec,
    VerificationContext,
    VerificationService,
    VerifierResult,
)
from model_gateway.interfaces import Usage
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, event, text
from zogo_worker.assembler import SharedServices, SqlRunnerAssembler
from zogo_worker.dispatch_gateway import SqlDispatchGateway
from zogo_worker.poller import Poller

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
MISSION_TYPE = "assessment"
LEASE_SECONDS = 3
POLL_SECONDS = 1
READ_PERMISSION = "cloud.read"
WRITE_PERMISSION = "cloud.write"
READ_A = "cloud_repo_read"
READ_B = "cloud_repo_scan"
WRITE = "cloud_restart"
REGISTRY_RULES = MissionTypeRuleRegistry({(APP, MISSION_TYPE): [RuleSpec("r1", True, "v", "ok")]})
_CLEANUP_TABLES = (
    "verification_check",
    "evidence_item",
    "action_receipt",
    "action_intent",
    "approval",
    "policy_decision",
    "mission_task_dependency",
    "mission_task",
    "agent_run",
    "tool_invocation",
    "mission_required_rule",
    "mission_idempotency",
    "mission_dispatch",
    "mission",
)
_READ_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"q": {"type": "string"}},
    "required": ["q"],
    "additionalProperties": False,
}
_WRITE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
    "additionalProperties": False,
}


class _Kill(BaseException):
    """A process death. Not an ``Exception``: nothing in the worker may swallow it."""


# ---------------------------------------------------------------------------- fakes


class _ReadAdapter:
    """Read-only tool. ``kill_next`` raises ``_Kill`` on the next call (the process dies)."""

    permissions = frozenset({READ_PERMISSION})
    version = "1"

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0
        self.kill_next = False

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.calls += 1
        if self.kill_next:
            self.kill_next = False
            raise _Kill
        return ToolResult(
            outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={"ok": True}
        )


class _WriteAdapter:
    name = WRITE
    version = "1"
    permissions = frozenset({WRITE_PERMISSION})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return f"service/{arguments['name']}", "restart"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        raise AssertionError("a write-capable tool is never executed by the invoker")


class _KillableProvider(FakeProvider):
    """Counts every call. ``kill_next`` records the call, then the process dies mid-call."""

    def __init__(self) -> None:
        super().__init__()
        self.kill_next = False

    async def call(self, op: ProviderOperation, idempotency_key: str) -> ProviderResponse:
        if self.kill_next:
            self.kill_next = False
            self.calls.append((op, idempotency_key))
            raise _Kill
        return await super().call(op, idempotency_key)


class _KillRuntime:
    """Planner that dies on its first call."""

    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, request: AgentRequest) -> AgentResult:
        self.calls += 1
        raise _Kill


class _Sink:
    def insert(self, *args: Any) -> None: ...

    def append(self, *args: Any) -> None: ...

    def decide(self, *args: Any) -> PolicyDecision:
        return PolicyDecision(decision="allow", reason_code="it", policy_version=1)

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        return PolicyDecision(decision="allow", reason_code="it", policy_version=1)


class _Store(SqlActionStore):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


class _CreateTx(SqlCreateTx):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


class _Engines:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def for_app(self, app_id: str) -> Engine:
        return self._engine


class _ObservedEvidenceVerifier:
    """Records one ``observed`` evidence item per call and reports the expected value."""

    def __init__(self, admin: Engine) -> None:
        self._admin = admin
        self.calls = 0

    async def verify(self, ctx: VerificationContext) -> VerifierResult:
        self.calls += 1
        evidence = uuid4()
        with self._admin.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO platform.evidence_item (evidence_id, tenant_id, app_id, "
                    "mission_id, label, provenance) VALUES (CAST(:e AS uuid), "
                    "CAST(:t AS uuid), :a, CAST(:m AS uuid), 'observed', CAST('{}' AS json))"
                ),
                {
                    "e": str(evidence),
                    "t": str(ctx.tenant_id),
                    "a": ctx.app_id,
                    "m": str(ctx.mission_id),
                },
            )
        return VerifierResult(observed="ok", evidence_ids=(evidence,))


# ---------------------------------------------------------------------------- environment


@dataclass
class _Env:
    admin: Engine
    tenant: UUID
    opened: list[Engine] = field(default_factory=list)

    def app_engine(self) -> Engine:
        """A new engine whose every transaction switches to the application role."""

        url = os.environ[ADMIN_URL].strip()
        engine = create_test_engine(
            normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True
        )

        @event.listens_for(engine, "begin")
        def _as_app_role(conn: Any) -> None:
            conn.exec_driver_sql(f"SET LOCAL ROLE {ROLE}")

        self.opened.append(engine)
        return engine


@pytest.fixture
def env() -> Iterator[_Env]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    admin = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True
    )
    state = _Env(admin, uuid4())
    try:
        yield state
    finally:
        for table in _CLEANUP_TABLES:
            # Append-only triggers or a missing table must not hide the test result.
            with suppress(Exception), admin.begin() as conn:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                    {"t": str(state.tenant)},
                )
        for engine in state.opened:
            engine.dispose()
        admin.dispose()


@dataclass
class _Tools:
    registry: ToolRegistry
    read_a: _ReadAdapter
    read_b: _ReadAdapter


def _tools() -> _Tools:
    registry = ToolRegistry()
    read_a, read_b = _ReadAdapter(READ_A), _ReadAdapter(READ_B)
    for adapter in (read_a, read_b):
        registry.register(
            ToolRegistration(
                name=adapter.name,
                version="1",
                input_schema=_READ_SCHEMA,
                output_schema={"type": "object"},
                permissions=frozenset({READ_PERMISSION}),
                sensitivity=Sensitivity.READ,
                idempotent_safe=True,
                description="read",
            ),
            adapter,
        )
    registry.register(
        ToolRegistration(
            name=WRITE,
            version="1",
            input_schema=_WRITE_SCHEMA,
            output_schema={"type": "object"},
            permissions=frozenset({WRITE_PERMISSION}),
            sensitivity=Sensitivity.PRODUCTION_CHANGE,
            idempotent_safe=False,
            description="Restart a service",
        ),
        _WriteAdapter(),
    )
    return _Tools(registry, read_a, read_b)


def _plan(*tasks: dict[str, object]) -> AgentResult:
    return AgentResult(
        run_id=uuid4(),
        outcome="completed",
        output={"tasks": list(tasks)},
        usage=Usage(tokens_in=1, tokens_out=1, cost_micro_usd=0, usage_source="estimated"),
        steps=0,
        tool_calls=0,
        repair_attempts=0,
        model_profile_used="fake",
    )


def _read_task(name: str, tool: str, *depends_on: str) -> dict[str, object]:
    return {
        "name": name,
        "tool_name": tool,
        "tool_version": "1",
        "input": {"q": name},
        "depends_on": list(depends_on),
    }


def _write_task(name: str, *depends_on: str) -> dict[str, object]:
    return {
        "name": name,
        "tool_name": WRITE,
        "tool_version": "1",
        "input": {"name": "api"},
        "depends_on": list(depends_on),
    }


def _worker(
    env: _Env,
    owner: str,
    tools: _Tools,
    runtime: Any,
    verifier: _ObservedEvidenceVerifier,
    provider: FakeProvider | None = None,
) -> Poller:
    """One worker process: its own engine, its own runtime, shared fakes for counting."""

    engine = env.app_engine()
    sink = _Sink()
    providers = {(WRITE, "1"): provider} if provider is not None else {}

    def executor_for(
        eng: Engine, claim: DispatchClaim, fenced: DispatchFencedTxProvider
    ) -> ActionExecutorPort:
        base = leased_action_store(eng, UUID(claim.tenant_id), claim.app_id, claim)
        store = _Store(base._opener, UUID(claim.tenant_id), claim.app_id)  # noqa: SLF001
        return ActionExecutor(tools.registry, providers, sink, store, fenced)

    def verifier_for(eng: Engine, claim: DispatchClaim) -> VerifierPort:
        store = leased_verification_store(eng, UUID(claim.tenant_id), claim.app_id, claim)
        return VerificationService(store, {"v": verifier})

    services = SharedServices(
        registry=tools.registry,
        mission_types={
            MISSION_TYPE: MissionTypeConfig(
                frozenset({(READ_A, "1"), (READ_B, "1"), (WRITE, "1")}),
                frozenset({READ_PERMISSION, WRITE_PERMISSION}),
            )
        },
        runner_settings=RunnerSettings(),
        housekeeping_runtime=FakeRuntime(),
        runtime_for=lambda deps: runtime,
        invocations_for=lambda eng, claim: sink,
        events_for=lambda eng, claim: sink,
        policy_for=lambda eng, claim: sink,
        executor_for=executor_for,
        verifier_for=verifier_for,
    )
    engines = _Engines(engine)
    return Poller(
        app_ids=[APP],
        gateway=SqlDispatchGateway(engines),  # type: ignore[arg-type]
        assembler=SqlRunnerAssembler(engines, services, owner),  # type: ignore[arg-type]
        owner=owner,
        poll_interval_seconds=POLL_SECONDS,
        lease_seconds=LEASE_SECONDS,
    )


# ---------------------------------------------------------------------------- helpers


@contextmanager
def _api_opener_scope(engine: Engine, tenant: UUID) -> Iterator[CreateTx]:
    with scoped_transaction(engine, tenant, APP) as session:
        yield _CreateTx(session, tenant, APP)


def _create_mission(env: _Env, api: Engine) -> UUID:
    """The API request: one committed mission, its dispatch row and its required-rule snapshot."""

    result = MissionService().create(
        lambda: _api_opener_scope(api, env.tenant),
        CreateActor(IdentityKey("iss", "sub"), "corr-z004"),
        CreateCommand(
            mission_id=uuid4(),
            app_id=APP,
            mission_type=MISSION_TYPE,
            objective="check the repository",
            request_hash="hash",
            idempotency_key=f"k-{uuid4().hex}",
            deadline_seconds=3600,
        ),
        rule_registry=REGISTRY_RULES,
    )
    return result.mission.mission_id


def _scalar(engine: Engine, sql: str, **params: object) -> Any:
    with engine.connect() as conn:
        value = conn.execute(text(sql), {k: str(v) for k, v in params.items()}).scalar_one()
        conn.rollback()
    return value


def _state(engine: Engine, mission: UUID) -> str:
    return str(
        _scalar(
            engine,
            "SELECT CAST(state AS text) FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=mission,
        )
    )


def _history(engine: Engine, mission: UUID) -> list[tuple[int, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT sequence, CAST(event_type AS text) FROM platform.mission_event "
                "WHERE mission_id = CAST(:m AS uuid) ORDER BY sequence"
            ),
            {"m": str(mission)},
        ).all()
        conn.rollback()
    return [(int(r[0]), str(r[1])) for r in rows]


def _assert_contiguous(history: list[tuple[int, str]]) -> None:
    sequences = [s for s, _ in history]
    assert sequences, "the mission has no events"
    assert sequences == list(range(sequences[0], sequences[0] + len(sequences)))


def _tasks(engine: Engine, mission: UUID) -> dict[str, tuple[str, int]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT name, CAST(status AS text), attempt_count FROM platform.mission_task "
                "WHERE mission_id = CAST(:m AS uuid)"
            ),
            {"m": str(mission)},
        ).all()
        conn.rollback()
    return {str(r[0]): (str(r[1]), int(r[2])) for r in rows}


def _dispatch(engine: Engine, mission: UUID) -> Any:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT CAST(dispatch_id AS text) AS dispatch_id, lease_epoch, lease_owner "
                "FROM platform.mission_dispatch WHERE mission_id = CAST(:m AS uuid)"
            ),
            {"m": str(mission)},
        ).one()
        conn.rollback()
    return row


def _expire_lease(engine: Engine, mission: UUID) -> None:
    """The fake clock: the lease runs out now, without sleeping."""

    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE platform.mission_dispatch SET lease_expires_at = now() - interval "
                "'1 second' WHERE mission_id = CAST(:m AS uuid)"
            ),
            {"m": str(mission)},
        )


def _kill_worker(poller: Poller) -> None:
    with pytest.raises(_Kill):
        poller.run(once=True)


def _count(engine: Engine, table: str, mission: UUID) -> int:
    return int(
        _scalar(
            engine,
            f"SELECT count(*) FROM platform.{table} WHERE mission_id = CAST(:m AS uuid)",
            m=mission,
        )
    )


# ---------------------------------------------------------------------------- tests


def test_killed_planner_is_reclaimed_after_the_api_is_gone(env: _Env) -> None:
    """API terminated after the commit, worker dies while planning, a later worker finishes."""

    tools = _tools()
    verifier = _ObservedEvidenceVerifier(env.admin)
    api = env.app_engine()
    mission = _create_mission(env, api)
    api.dispose()  # the API process is gone; the committed mission is all that remains
    assert _state(env.admin, mission) == "queued"

    killed_runtime = _KillRuntime()
    _kill_worker(_worker(env, "w-1", tools, killed_runtime, verifier))
    assert killed_runtime.calls == 1 and _state(env.admin, mission) == "planning"
    assert _dispatch(env.admin, mission).lease_epoch == 1

    runtime = FakeRuntime([_plan(_read_task("scan", READ_A))])
    second = _worker(env, "w-2", tools, runtime, verifier)
    assert second.run(once=True).claimed == 0  # the lease of the dead worker is still live
    _expire_lease(env.admin, mission)
    stats = second.run(once=True)

    assert stats.claimed == 1 and stats.failed == 0
    assert _state(env.admin, mission) == "succeeded"
    assert len(runtime.inputs) == 1  # planned exactly once, by the second worker
    assert tools.read_a.calls == 1
    assert _tasks(env.admin, mission) == {"scan": ("succeeded", 1)}
    dispatch = _dispatch(env.admin, mission)
    assert dispatch.lease_epoch == 2 and dispatch.lease_owner is None
    _assert_contiguous(_history(env.admin, mission))


def test_killed_between_tasks_resumes_and_does_not_rerun_succeeded_tasks(env: _Env) -> None:
    tools = _tools()
    verifier = _ObservedEvidenceVerifier(env.admin)
    api = env.app_engine()
    mission = _create_mission(env, api)
    tools.read_b.kill_next = True  # the process dies while the second task is running

    first_runtime = FakeRuntime(
        [_plan(_read_task("first", READ_A), _read_task("second", READ_B, "first"))]
    )
    _kill_worker(_worker(env, "w-1", tools, first_runtime, verifier))

    assert _state(env.admin, mission) == "running"
    assert _tasks(env.admin, mission) == {"first": ("succeeded", 1), "second": ("running", 1)}
    before_restart = _history(env.admin, mission)
    _assert_contiguous(before_restart)

    api.dispose()  # restart the API during the running mission
    new_api = env.app_engine()
    assert _history(new_api, mission) == before_restart  # same history through the new process
    assert _state(new_api, mission) == "running"

    second_runtime = FakeRuntime()
    second = _worker(env, "w-2", tools, second_runtime, verifier)
    assert second.run(once=True).claimed == 0  # live lease: nothing to claim yet
    _expire_lease(env.admin, mission)
    stats = second.run(once=True)

    assert stats.claimed == 1 and stats.failed == 0
    assert _state(env.admin, mission) == "succeeded"
    assert second_runtime.inputs == []  # the stored plan was used, nothing was planned again
    assert tools.read_a.calls == 1  # the succeeded task did not run again
    assert tools.read_b.calls == 2  # the killed attempt, then one safe re-run
    assert _tasks(env.admin, mission) == {"first": ("succeeded", 1), "second": ("succeeded", 2)}
    assert _dispatch(env.admin, mission).lease_epoch == 2
    after = _history(env.admin, mission)
    assert after[: len(before_restart)] == before_restart  # earlier history is unchanged
    assert "task_reset" in [kind for _, kind in after[len(before_restart) :]]
    _assert_contiguous(after)
    assert verifier.calls == 1


def test_write_action_is_applied_once_across_a_worker_restart(env: _Env) -> None:
    tools = _tools()
    verifier = _ObservedEvidenceVerifier(env.admin)
    provider = _KillableProvider()
    mission = _create_mission(env, env.app_engine())
    tools.read_b.kill_next = True  # the process dies after the write is confirmed

    runtime = FakeRuntime([_plan(_write_task("restart"), _read_task("check", READ_B, "restart"))])
    _kill_worker(_worker(env, "w-1", tools, runtime, verifier, provider))

    assert len(provider.calls) == 1
    assert _tasks(env.admin, mission)["restart"] == ("succeeded", 1)

    second = _worker(env, "w-2", tools, FakeRuntime(), verifier, provider)
    _expire_lease(env.admin, mission)
    stats = second.run(once=True)

    assert stats.claimed == 1 and stats.failed == 0
    assert _state(env.admin, mission) == "succeeded"
    assert len(provider.calls) == 1  # one provider call for the one write-capable action
    assert len(set(provider.keys)) == 1 and provider.keys[0].startswith(f"{mission}:")
    assert _tasks(env.admin, mission) == {
        "restart": ("succeeded", 1),
        "check": ("succeeded", 2),
    }
    assert _count(env.admin, "action_intent", mission) == 1
    assert _count(env.admin, "action_receipt", mission) == 1
    assert (
        _scalar(
            env.admin,
            "SELECT CAST(status AS text) FROM platform.action_intent "
            "WHERE mission_id = CAST(:m AS uuid)",
            m=mission,
        )
        == "confirmed_applied"
    )
    _assert_contiguous(_history(env.admin, mission))


def test_intended_intent_after_a_kill_goes_to_needs_attention_without_a_second_call(
    env: _Env,
) -> None:
    tools = _tools()
    verifier = _ObservedEvidenceVerifier(env.admin)
    provider = _KillableProvider()
    provider.kill_next = True  # the process dies inside the provider call
    mission = _create_mission(env, env.app_engine())

    runtime = FakeRuntime([_plan(_write_task("restart"))])
    _kill_worker(_worker(env, "w-1", tools, runtime, verifier, provider))

    assert len(provider.calls) == 1
    assert _state(env.admin, mission) == "running"
    assert _tasks(env.admin, mission)["restart"] == ("running", 1)
    assert (
        _scalar(
            env.admin,
            "SELECT CAST(status AS text) FROM platform.action_intent "
            "WHERE mission_id = CAST(:m AS uuid)",
            m=mission,
        )
        == "intended"
    )

    second = _worker(env, "w-2", tools, FakeRuntime(), verifier, provider)
    _expire_lease(env.admin, mission)
    stats = second.run(once=True)

    assert stats.claimed == 1 and stats.failed == 0
    assert _state(env.admin, mission) == "needs_attention"
    assert _tasks(env.admin, mission)["restart"] == ("needs_attention", 1)
    assert (
        _scalar(
            env.admin,
            "SELECT CAST(status AS text) FROM platform.action_intent "
            "WHERE mission_id = CAST(:m AS uuid)",
            m=mission,
        )
        == "unresolved"
    )
    assert len(provider.calls) == 1  # the unknown outcome was never retried
    assert _count(env.admin, "action_receipt", mission) == 0

    # No automatic exit from needs_attention: later polls claim nothing and call nothing.
    _expire_lease(env.admin, mission)
    later = second.run(once=True)
    assert later.claimed == stats.claimed
    assert _state(env.admin, mission) == "needs_attention"
    assert len(provider.calls) == 1
    _assert_contiguous(_history(env.admin, mission))
