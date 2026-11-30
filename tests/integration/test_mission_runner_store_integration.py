"""Database tests for ``SqlRunnerStore`` driven by ``WorkerRunner`` (task 6.3). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role), which may be the Supabase
session pooler. Seed rows and assertions use that role. The runner's own transactions go through
``FencedTx`` (leased) or ``scoped_transaction`` (housekeeping) and switch to the application role
with ``SET LOCAL ROLE zogo_app_cloud`` so RLS and column grants apply to every store statement.
Only ``set_config(..., true)`` and ``SET LOCAL`` are used and UUIDs are bound as text and cast in
SQL, so a transaction pooler needs no session state.

The tests commit rows (the store opens its own connections) under a random tenant and remove
everything they can in teardown. ``mission_event`` and ``audit_event`` are append-only by trigger,
so their rows stay behind under the random tenant. Use a disposable or test database.
"""

# ruff: noqa: S608
# Only constant SQL fragments are joined into statements. Every value is bound.
from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.runtime import FakeRuntime
from agent_runtime.schemas.request_result import AgentResult
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import PolicyDecision, Sensitivity, ToolRegistration
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.runner_store import (
    SqlRunnerStore,
    housekeeping_runner_store,
    leased_runner_store,
)
from mission_core.services.runner_ports import MissionTypeConfig
from mission_core.services.tool_invoker import ToolInvoker
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner
from model_gateway.interfaces import Usage
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"q": {"type": "string"}},
    "required": ["q"],
    "additionalProperties": False,
}
CONFIG = MissionTypeConfig(
    frozenset({("cloud_repo_read", "1"), ("cloud_issue_create", "1")}),
    frozenset({"cloud.read", "cloud.write"}),
)
_ROW_TABLES = (
    "action_intent",
    "approval",
    "mission_task_dependency",
    "mission_task",
    "agent_run",
    "mission_dispatch",
    "mission",
)


def _as_app_role(session: Session) -> None:
    session.execute(text(f"SET LOCAL ROLE {ROLE}"))


@dataclass(frozen=True)
class _Claim:
    dispatch_id: str
    lease_epoch: int
    lease_owner: str


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def tenant(engine: Engine) -> Iterator[UUID]:
    tenant_id = new_demo_tenant(engine)
    try:
        yield tenant_id
    finally:
        with engine.begin() as conn:
            for table in _ROW_TABLES:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),  # noqa: S608
                    {"t": str(tenant_id)},
                )


def _rows(engine: Engine, sql: str, **params: object) -> list[Any]:
    with engine.connect() as conn:
        found = conn.execute(text(sql), {k: str(v) for k, v in params.items()}).all()
        conn.rollback()
    return list(found)


def _seed_mission(
    engine: Engine,
    tenant: UUID,
    state: str,
    *,
    deadline: str = "now() + interval '1 day'",
    lease: str = "live",
    epoch: int = 6,
) -> tuple[UUID, UUID]:
    """Insert a mission and its dispatch row. ``lease`` is ``live`` or ``none``."""
    mission, dispatch = uuid4(), uuid4()
    lease_sql = (
        "'w-2', :epoch, now() + interval '1 hour'" if lease == "live" else "NULL, :epoch, NULL"
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'check the repository', :state, 'none', 'iss', "
                f"'sub', 'corr', :key, 'hash', {deadline})"  # noqa: S608 (constant fragment)
            ),
            {"m": str(mission), "t": str(tenant), "a": APP, "state": state, "key": uuid4().hex},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id, lease_owner, lease_epoch, lease_expires_at) VALUES "
                f"(CAST(:d AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, {lease_sql})"  # noqa: S608
            ),
            {"d": str(dispatch), "m": str(mission), "t": str(tenant), "a": APP, "epoch": epoch},
        )
    return mission, dispatch


def _seed_task(
    engine: Engine,
    tenant: UUID,
    mission: UUID,
    name: str,
    status: str,
    *,
    seq: int,
    attempts: int = 0,
    safe: bool = True,
    tool: str = "cloud_repo_read",
    depends_on: tuple[UUID, ...] = (),
) -> UUID:
    task = uuid4()
    envelope = f'{{"v":1,"seq":{seq},"input":{{"q":"{name}"}}}}'
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, name, "
                "tool_name, tool_version, status, attempt_count, idempotent_safe, "
                "correlation_id, input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, :n, :tool, '1', :s, :c, :safe, 'corr', :ref)"
            ),
            {
                "i": str(task),
                "m": str(mission),
                "t": str(tenant),
                "a": APP,
                "n": name,
                "tool": tool,
                "s": status,
                "c": attempts,
                "safe": safe,
                "ref": envelope,
            },
        )
        for parent in depends_on:
            conn.execute(
                text(
                    "INSERT INTO platform.mission_task_dependency (tenant_id, app_id, "
                    "mission_id, task_id, depends_on_task_id) VALUES (CAST(:t AS uuid), :a, "
                    "CAST(:m AS uuid), CAST(:i AS uuid), CAST(:p AS uuid))"
                ),
                {"t": str(tenant), "a": APP, "m": str(mission), "i": str(task), "p": str(parent)},
            )
    return task


def _state(engine: Engine, mission: UUID) -> tuple[str, str]:
    row = _rows(
        engine,
        "SELECT state, state_reason FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        m=mission,
    )[0]
    return str(row[0]), str(row[1])


def _task(engine: Engine, task: UUID) -> tuple[str, int]:
    row = _rows(
        engine,
        "SELECT status, attempt_count FROM platform.mission_task WHERE task_id = CAST(:i AS uuid)",
        i=task,
    )[0]
    return str(row[0]), int(row[1])


def _transitions(engine: Engine, mission: UUID) -> list[str]:
    rows = _rows(
        engine,
        "SELECT payload->>'transition' FROM platform.mission_event "
        "WHERE mission_id = CAST(:m AS uuid) AND event_type = 'state_transition' "
        "ORDER BY sequence",
        m=mission,
    )
    return [str(r[0]) for r in rows]


def _event_types(engine: Engine, mission: UUID) -> list[str]:
    rows = _rows(
        engine,
        "SELECT event_type FROM platform.mission_event WHERE mission_id = CAST(:m AS uuid) "
        "ORDER BY sequence",
        m=mission,
    )
    return [str(r[0]) for r in rows]


class Adapter:
    """Read-only tool. Records each call and the running-task count seen in the database."""

    name = "cloud_repo_read"
    version = "1"
    permissions = frozenset({"cloud.read"})

    def __init__(self, engine: Engine | None = None, mission: UUID | None = None) -> None:
        self.engine = engine
        self.mission = mission
        self.inputs: list[object] = []
        self.running_seen: list[int] = []

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.inputs.append(payload.get("q"))
        if self.engine is not None and self.mission is not None:
            row = _rows(
                self.engine,
                "SELECT count(*) FROM platform.mission_task "
                "WHERE mission_id = CAST(:m AS uuid) AND status = 'running'",
                m=self.mission,
            )[0]
            self.running_seen.append(int(row[0]))
        return ToolResult(
            outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={"ok": True}
        )


class _Sink:
    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        pass

    def append(
        self, mission_id: UUID, event_type: str, correlation_id: str, payload: dict[str, object]
    ) -> None:
        pass


class _Policy:
    def decide(self, context: Any, sensitivity: Any, approval_mandatory: bool) -> PolicyDecision:
        return PolicyDecision(decision="allow", reason_code="t", policy_version=1)


class _NoFence:
    def for_registration(self, registration: object) -> object | None:
        return None


def _registry(adapter: Adapter) -> ToolRegistry:
    registry = ToolRegistry()
    out: dict[str, object] = {"type": "object"}
    registry.register(
        ToolRegistration(
            name="cloud_repo_read",
            version="1",
            input_schema=SCHEMA,
            output_schema=out,
            permissions=frozenset({"cloud.read"}),
            sensitivity=Sensitivity.READ,
            idempotent_safe=True,
            description="read",
        ),
        adapter,
    )
    write_adapter = Adapter()
    write_adapter.name = "cloud_issue_create"
    registry.register(
        ToolRegistration(
            name="cloud_issue_create",
            version="1",
            input_schema=SCHEMA,
            output_schema=out,
            permissions=frozenset({"cloud.write"}),
            sensitivity=Sensitivity.WRITE,
            idempotent_safe=False,
            description="write",
        ),
        write_adapter,
    )
    return registry


def _plan(*tasks: tuple[str, list[str]]) -> AgentResult:
    return AgentResult(
        run_id=uuid4(),
        outcome="completed",
        output={
            "tasks": [
                {
                    "name": name,
                    "tool_name": "cloud_repo_read",
                    "tool_version": "1",
                    "input": {"q": name},
                    "depends_on": deps,
                }
                for name, deps in tasks
            ]
        },
        usage=Usage(tokens_in=7, tokens_out=3, cost_micro_usd=0, usage_source="estimated"),
        steps=0,
        tool_calls=0,
        repair_attempts=0,
        model_profile_used="fake",
    )


@dataclass(frozen=True)
class _Run:
    runner: WorkerRunner
    claim: WorkerClaim
    adapter: Adapter
    store: SqlRunnerStore


def _leased_run(
    engine: Engine,
    tenant: UUID,
    mission: UUID,
    dispatch: UUID,
    *,
    epoch: int = 6,
    results: list[AgentResult] | None = None,
) -> _Run:
    adapter = Adapter(engine, mission)
    registry = _registry(adapter)
    store = leased_runner_store(
        engine, tenant, APP, _Claim(str(dispatch), epoch, "w-2"), session_hook=_as_app_role
    )
    fenced = _NoFence()
    sink = _Sink()
    runner = WorkerRunner(
        FakeRuntime(results or []),
        object(),
        store=store,
        registry=registry,
        invoker=ToolInvoker(registry, sink, sink, _Policy(), fenced),
        fenced=fenced,
        mission_types={"t": CONFIG},
    )
    claim = WorkerClaim(str(tenant), APP, str(mission), str(dispatch), "corr")
    return _Run(runner, claim, adapter, store)


def test_plan_is_persisted_with_dependencies_and_tokens(engine: Engine, tenant: UUID) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "queued")
    rig = _leased_run(engine, tenant, mission, dispatch, results=[_plan(("a", []), ("b", ["a"]))])
    result = asyncio.run(rig.runner.run(rig.claim))
    assert result.outcome == "verifying"
    assert _state(engine, mission)[0] == "verifying"
    assert _transitions(engine, mission) == ["M1", "M2", "M7"]
    assert "plan_accepted" in _event_types(engine, mission)
    tasks = _rows(
        engine,
        "SELECT name, status, attempt_count, input_ref FROM platform.mission_task "
        "WHERE mission_id = CAST(:m AS uuid) ORDER BY name",
        m=mission,
    )
    assert [(t[0], t[1], t[2]) for t in tasks] == [("a", "succeeded", 1), ("b", "succeeded", 1)]
    assert '"seq":0' in tasks[0][3] and '"seq":1' in tasks[1][3]
    deps = _rows(
        engine,
        "SELECT t.name, p.name FROM platform.mission_task_dependency d "
        "JOIN platform.mission_task t ON t.task_id = d.task_id "
        "JOIN platform.mission_task p ON p.task_id = d.depends_on_task_id "
        "WHERE d.mission_id = CAST(:m AS uuid)",
        m=mission,
    )
    assert [(d[0], d[1]) for d in deps] == [("b", "a")]
    run = _rows(
        engine,
        "SELECT tokens_in, tokens_out, outcome, ended_at IS NOT NULL FROM platform.agent_run "
        "WHERE mission_id = CAST(:m AS uuid)",
        m=mission,
    )[0]
    assert (run[0], run[1], run[2], run[3]) == (7, 3, "completed", True)


def test_one_task_runs_at_a_time(engine: Engine, tenant: UUID) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "queued")
    rig = _leased_run(
        engine, tenant, mission, dispatch, results=[_plan(("a", []), ("b", []), ("c", []))]
    )
    asyncio.run(rig.runner.run(rig.claim))
    assert rig.adapter.inputs == ["a", "b", "c"]
    assert rig.adapter.running_seen == [1, 1, 1]
    # The database refuses a second running task for the same mission.
    first = _seed_task(engine, tenant, mission, "x", "running", seq=9)
    second = _seed_task(engine, tenant, mission, "y", "pending", seq=10)
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE platform.mission_task SET status = 'running' "
                    "WHERE task_id = CAST(:i AS uuid)"
                ),
                {"i": str(second)},
            )
    assert _task(engine, first)[0] == "running" and _task(engine, second)[0] == "pending"


def test_idempotent_running_task_is_requeued_on_reclaim(engine: Engine, tenant: UUID) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "running")
    first = _seed_task(engine, tenant, mission, "a", "running", seq=0, attempts=1, safe=True)
    second = _seed_task(engine, tenant, mission, "b", "pending", seq=1, depends_on=(first,))
    rig = _leased_run(engine, tenant, mission, dispatch)
    result = asyncio.run(rig.runner.run(rig.claim))
    assert result.outcome == "verifying"
    assert rig.adapter.inputs == ["a", "b"]
    assert _task(engine, first) == ("succeeded", 2)
    assert _task(engine, second) == ("succeeded", 1)
    assert "task_reset" in _event_types(engine, mission)
    assert _transitions(engine, mission) == ["M7"]


def test_intended_intent_becomes_unresolved_with_m9_on_reclaim(
    engine: Engine, tenant: UUID
) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "running")
    task = _seed_task(
        engine,
        tenant,
        mission,
        "w",
        "running",
        seq=0,
        attempts=1,
        safe=False,
        tool="cloud_issue_create",
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, mission_id, "
                "task_id, idempotency_key, action_hash, target, status) VALUES "
                "(gen_random_uuid(), CAST(:t AS uuid), :a, CAST(:m AS uuid), CAST(:i AS uuid), "
                ":k, :h, 'repo', 'intended')"
            ),
            {
                "t": str(tenant),
                "a": APP,
                "m": str(mission),
                "i": str(task),
                "k": uuid4().hex,
                "h": "0" * 64,
            },
        )
    rig = _leased_run(engine, tenant, mission, dispatch)
    result = asyncio.run(rig.runner.run(rig.claim))
    assert result.outcome == "needs_attention"
    assert _state(engine, mission) == ("needs_attention", "unresolved_action")
    assert _transitions(engine, mission) == ["M9"]
    assert _task(engine, task)[0] == "needs_attention"
    status = _rows(
        engine,
        "SELECT status FROM platform.action_intent WHERE task_id = CAST(:i AS uuid)",
        i=task,
    )[0][0]
    assert status == "unresolved"
    assert rig.adapter.inputs == []  # the write is never repeated
    assert "action_unresolved" in _event_types(engine, mission)
    audit = _rows(
        engine,
        "SELECT count(*) FROM platform.audit_event WHERE mission_id = CAST(:m AS uuid) "
        "AND action = 'action_unresolved'",
        m=mission,
    )[0][0]
    assert audit == 1


def test_succeeded_tasks_are_never_rerun(engine: Engine, tenant: UUID) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "running")
    done = _seed_task(engine, tenant, mission, "a", "succeeded", seq=0, attempts=1)
    pending = _seed_task(engine, tenant, mission, "b", "pending", seq=1, depends_on=(done,))
    rig = _leased_run(engine, tenant, mission, dispatch)
    asyncio.run(rig.runner.run(rig.claim))
    assert rig.adapter.inputs == ["b"]
    assert _task(engine, done) == ("succeeded", 1)
    assert _task(engine, pending) == ("succeeded", 1)


def test_reclaimed_worker_is_fenced_and_writes_nothing(engine: Engine, tenant: UUID) -> None:
    mission, dispatch = _seed_mission(engine, tenant, "running", epoch=6)
    task = _seed_task(engine, tenant, mission, "a", "pending", seq=0)
    rig = _leased_run(engine, tenant, mission, dispatch, epoch=5)  # the database is at epoch 6
    result = asyncio.run(rig.runner.run(rig.claim))
    assert result.outcome == "stale_lease"
    assert _state(engine, mission)[0] == "running"
    assert _task(engine, task) == ("pending", 0)
    assert _event_types(engine, mission) == []
    assert rig.adapter.inputs == []


@pytest.mark.parametrize(
    ("state", "transition"),
    [("queued", "M19"), ("running", "M8")],
)
def test_housekeeping_expires_deadline_only_for_unleased_active_missions(
    engine: Engine, tenant: UUID, state: str, transition: str
) -> None:
    past = "now() - interval '1 minute'"
    due, _ = _seed_mission(engine, tenant, state, deadline=past, lease="none")
    leased, _ = _seed_mission(engine, tenant, state, deadline=past, lease="live")
    attention, _ = _seed_mission(engine, tenant, "needs_attention", deadline=past, lease="none")
    store = housekeeping_runner_store(engine, tenant, APP, session_hook=_as_app_role)
    runner = WorkerRunner(FakeRuntime([]), object(), store=store)
    applied = runner.housekeeping()
    assert applied == [(str(due), transition)]
    assert _state(engine, due) == ("failed", "deadline_exceeded")
    assert _transitions(engine, due) == [transition]
    assert _state(engine, leased)[0] == state  # a live lease is never overridden
    assert _state(engine, attention)[0] == "needs_attention"  # R14.12


def test_housekeeping_store_refuses_worker_only_steps(engine: Engine, tenant: UUID) -> None:
    store = housekeeping_runner_store(engine, tenant, APP, session_hook=_as_app_role)
    with pytest.raises(RuntimeError):
        store.start_task(uuid4())
