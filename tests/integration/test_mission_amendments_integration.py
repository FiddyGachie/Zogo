"""Integration tests for the accepted mission-engine amendments (task 15.7). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role, which may be the Supabase session
pooler). Seed rows and assertions use that role. The code under test runs through
``scoped_transaction`` / ``FencedTx`` and then ``SET LOCAL ROLE zogo_app_cloud`` or
``zogo_app_home``, so RLS and column grants apply. Only ``set_config(..., true)`` and ``SET LOCAL``
are used, so nothing is set at session level and the pooler cannot leak settings. Identifiers are
bound with ``CAST(:x AS uuid)`` and read back with ``CAST(col AS text)``.

Covered here (not repeated from the fenced-tx, worker-entrypoint or policy-service modules):

* terminal hook rollback, ordered commit, M20 after the attempt limit, no M20 from
  ``needs_attention`` (R26)
* ``db_writing`` factory from the shared provider: row present with a valid lease, absent after a
  reclaim (R27)
* one ``FencedTxProvider`` per claim shared by invoker, runner and broker bundle (R27.9)
* events written by the agent-runtime broker carry ``zogo-system`` / ``agent_runtime`` (R29.7)
* mandatory-approval self-check disables the tool (R25)
* per-app approval TTL ceiling and quarantine with ``approval_ttl_mismatch`` (R11.12 to R11.15)
* identity key equality in the self-approval and own-mission checks (R29.2)

The definitive-error case (provider call count 0, intent ``confirmed_not_applied``) is asserted in
``test_uncertain_side_effect_integration.py`` and is not repeated.

Rows are committed under the demo tenant and removed by mission id in teardown. ``mission_event``
and ``audit_event`` are append-only by trigger, so those rows stay behind. Use a disposable or test
database.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.runtime import FakeRuntime
from agent_runtime.schemas.request_result import RuntimeContext
from agent_runtime.tools.broker import ToolBroker
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.action_hash import ActionHashInput
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    MissionState,
    PolicyDecision,
    Sensitivity,
    StaleLeaseError,
    ToolRegistration,
)
from mission_core.domain.reconcile import ReconcileAction
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.approval_tx import SqlApprovalTx
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.repositories.mission_entities import ActorIdentity
from mission_core.repositories.reconcile_tx import SqlCancelTx, SqlReconcileTx
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRecord,
    ApprovalService,
    MissionRef,
)
from mission_core.services.cancel_ports import (
    CancelActor,
    CancelCommand,
    CancelError,
    CancelResult,
    CancelTx,
)
from mission_core.services.fenced_tx import DispatchFencedTxProvider, FencedTx
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileTx,
)
from mission_core.services.runner_ports import RunnerSettings
from mission_core.services.terminal_hooks import (
    TerminalContext,
    VerificationSummary,
    register_terminal_hook,
)
from mission_core.services.tool_invoker import InvocationScope, ToolInvoker
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from platform_core.seed import constants
from policy.evaluator import PolicyRule
from policy.policy_startup import NoStartupRules, policy_startup_checks
from policy.repositories import SqlPolicyDecisionSink, SqlPolicyRuleSource, parse_rule
from policy.service import PolicyService
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor
from zogo_worker.assembler import SharedServices, SqlRunnerAssembler
from zogo_worker.production import LeasedEventSink

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
TENANT = constants.TENANT_ALPHA_ID
SCHEMA = "zogo_amend_test"
OWNER = IdentityKey("iss", "sub")  # the actor the seed writes on a mission
MAX_HOOK_ATTEMPTS = 3  # ZOGO_TERMINAL_HOOK_MAX_ATTEMPTS default
NOW = datetime.now(UTC)
_ROW_TABLES = ("action_intent", "approval", "mission_task", "mission_dispatch", "mission")


# ------------------------------------------------------------------------------ fixtures


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    with eng.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        conn.execute(text(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.tool_row (id uuid, note text)"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {ROLE}"))
        conn.execute(text(f"GRANT SELECT, INSERT ON {SCHEMA}.tool_row TO {ROLE}"))
    try:
        yield eng
    finally:
        with eng.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        eng.dispose()


@dataclass(frozen=True)
class _Seeded:
    mission: UUID
    task: UUID
    mission_type: str


class _Seeds:
    """Committed seed rows, removed by mission id."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.missions: list[UUID] = []

    def mission(
        self,
        *,
        state: str = "running",
        reason: str = "none",
        task_status: str = "pending",
        hook_failures: int = 0,
        pending_approval: bool = False,
        intent: bool = False,
        actor: IdentityKey = OWNER,
    ) -> _Seeded:
        mission_type = f"mt_{uuid4().hex[:10]}"
        with self.engine.begin() as conn:
            mission, task = _insert_mission(
                conn,
                TENANT,
                APP,
                mission_type=mission_type,
                state=state,
                reason=reason,
                task_status=task_status,
                hook_failures=hook_failures,
                actor=actor,
            )
            if pending_approval:
                _insert_approval(conn, mission, task)
            if intent:
                _insert_intent(conn, mission, task)
        self.missions.append(mission)
        return _Seeded(mission, task, mission_type)

    def dispatch(self, mission: UUID) -> DispatchClaim:
        dispatch = uuid4()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                    "app_id, lease_owner, lease_epoch, lease_expires_at) VALUES "
                    "(CAST(:d AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, 'w-1', 5, "
                    "now() + interval '1 hour')"
                ),
                {"d": str(dispatch), "m": str(mission), "t": str(TENANT), "a": APP},
            )
        return DispatchClaim(str(dispatch), str(mission), str(TENANT), APP, 5, "w-1", None)


@pytest.fixture
def seeds(engine: Engine) -> Iterator[_Seeds]:
    seeds = _Seeds(engine)
    try:
        yield seeds
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {SCHEMA}.tool_row"))
            for table in _ROW_TABLES:
                for mission in seeds.missions:
                    conn.execute(
                        text(f"DELETE FROM platform.{table} WHERE mission_id = CAST(:m AS uuid)"),
                        {"m": str(mission)},
                    )


@pytest.fixture
def hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate the process-wide terminal hook registry for one test."""
    import mission_core.services.terminal_hooks as registry

    monkeypatch.setattr(registry, "_HOOKS", {})


# ------------------------------------------------------------------------------ seed helpers


def _insert_mission(
    conn: Connection,
    tenant: UUID,
    app: str,
    *,
    mission_type: str = "reference_noop",
    state: str = "running",
    reason: str = "none",
    task_status: str = "pending",
    hook_failures: int = 0,
    actor: IdentityKey = OWNER,
    tool_name: str = "cloud_restart",
) -> tuple[UUID, UUID]:
    mission, task = uuid4(), uuid4()
    conn.execute(
        text(
            "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
            "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
            "idempotency_key, request_hash, deadline_at, terminal_hook_failures) VALUES "
            "(CAST(:m AS uuid), CAST(:t AS uuid), :a, :mt, 'restart a service', :s, :r, "
            ":ai, :asub, 'corr', :key, 'hash', now() + interval '1 day', :f)"
        ),
        {
            "m": str(mission),
            "t": str(tenant),
            "a": app,
            "mt": mission_type,
            "s": state,
            "r": reason,
            "ai": actor.issuer,
            "asub": actor.subject,
            "key": uuid4().hex,
            "f": hook_failures,
        },
    )
    conn.execute(
        text(
            "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, name, "
            "tool_name, tool_version, status, attempt_count, idempotent_safe, correlation_id, "
            "input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, "
            "'restart', :tool, '1', :st, 0, false, 'corr', "
            '\'{"v"\\:1,"seq"\\:0,"input":{"name":"api"}}\')'
        ),
        {
            "i": str(task),
            "m": str(mission),
            "t": str(tenant),
            "a": app,
            "tool": tool_name,
            "st": task_status,
        },
    )
    return mission, task


def _insert_approval(conn: Connection, mission: UUID, task: UUID) -> UUID:
    approval = uuid4()
    conn.execute(
        text(
            "INSERT INTO platform.approval (approval_id, tenant_id, app_id, mission_id, task_id, "
            "action_hash, action_summary, requester_issuer, requester_subject, status, "
            "created_at, expires_at) VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :a, "
            "CAST(:m AS uuid), CAST(:k AS uuid), :h, CAST('{}' AS json), 'iss', 'sub', "
            "'pending', now(), now() + interval '1 hour')"
        ),
        {
            "i": str(approval),
            "t": str(TENANT),
            "a": APP,
            "m": str(mission),
            "k": str(task),
            "h": "a" * 64,
        },
    )
    return approval


def _insert_intent(conn: Connection, mission: UUID, task: UUID) -> None:
    conn.execute(
        text(
            "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, mission_id, "
            "task_id, idempotency_key, action_hash, target, operation, status, expected_state) "
            "VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :a, CAST(:m AS uuid), CAST(:k AS uuid), "
            ":key, :h, 'service/api', 'restart', 'unresolved', CAST(:e AS json))"
        ),
        {
            "i": str(uuid4()),
            "t": str(TENANT),
            "a": APP,
            "m": str(mission),
            "k": str(task),
            "key": f"{mission}:{task}:0",
            "h": "a" * 64,
            "e": json.dumps({"applied": True, "operation": "restart"}),
        },
    )


def _row(engine: Engine, sql: str, **params: object) -> tuple[Any, ...]:
    with engine.connect() as conn:
        row = conn.execute(text(sql), params).one()
        conn.rollback()
    return tuple(row)


def _mission_row(engine: Engine, mission: UUID) -> tuple[Any, ...]:
    return _row(
        engine,
        "SELECT state, state_reason, terminal_hook_failures, cancel_requested_at IS NOT NULL "
        "FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        m=str(mission),
    )


def _status(engine: Engine, table: str, key: str, value: UUID) -> str:
    return str(
        _row(
            engine,
            f"SELECT status FROM platform.{table} WHERE {key} = CAST(:v AS uuid)",
            v=str(value),
        )[0]
    )


def _event_count(engine: Engine, mission: UUID, event_type: str) -> int:
    return int(
        _row(
            engine,
            "SELECT count(*) FROM platform.mission_event WHERE mission_id = CAST(:m AS uuid) "
            "AND event_type = :e",
            m=str(mission),
            e=event_type,
        )[0]
    )


def _audit_count(engine: Engine, mission: UUID, action: str) -> int:
    return int(
        _row(
            engine,
            "SELECT count(*) FROM platform.audit_event WHERE mission_id = CAST(:m AS uuid) "
            "AND action = :a",
            m=str(mission),
            a=action,
        )[0]
    )


# ------------------------------------------------------------------------------ service openers


class _CancelTx(SqlCancelTx):
    role: str | None = "member"

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.role


class _ReconcileTx(SqlReconcileTx):
    role: str | None = "admin"

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.role


def _cancel_opener(
    engine: Engine, role: str | None = "member"
) -> Callable[[], AbstractContextManager[CancelTx]]:
    @contextmanager
    def opener() -> Iterator[CancelTx]:
        with scoped_transaction(engine, TENANT, APP) as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            tx = _CancelTx(session, TENANT, APP)
            tx.role = role
            yield tx

    return opener


def _reconcile_opener(
    engine: Engine, role: str | None = "admin"
) -> Callable[[], AbstractContextManager[ReconcileTx]]:
    @contextmanager
    def opener() -> Iterator[ReconcileTx]:
        with scoped_transaction(engine, TENANT, APP) as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            tx = _ReconcileTx(session, TENANT, APP)
            tx.role = role
            yield tx

    return opener


def _cancel(
    engine: Engine, mission: UUID, identity: IdentityKey = OWNER, role: str | None = "member"
) -> CancelResult:
    return MissionService().cancel(
        _cancel_opener(engine, role),
        CancelActor(identity, "corr-amend"),
        mission,
        CancelCommand("stop"),
    )


def _reconcile(engine: Engine, mission: UUID, action: ReconcileAction) -> object:
    return MissionService().reconcile(
        _reconcile_opener(engine),
        ReconcileActor(IdentityKey("iss", "ada"), "corr-amend"),
        mission,
        ReconcileCommand(action, "checked", ()),
    )


def always_raises(context: TerminalContext, verification: VerificationSummary) -> None:
    raise RuntimeError("boom")


# ------------------------------------------------------------------------------ R26 terminal hooks


def test_failing_hook_rolls_back_the_cancel_and_the_failure_is_recorded_separately(
    engine: Engine, seeds: _Seeds, hooks: None
) -> None:
    seeded = seeds.mission(pending_approval=True)
    register_terminal_hook(APP, seeded.mission_type, always_raises)
    approval = _row(
        engine,
        "SELECT CAST(approval_id AS text) FROM platform.approval "
        "WHERE mission_id = CAST(:m AS uuid)",
        m=str(seeded.mission),
    )[0]

    with pytest.raises(CancelError) as err:
        _cancel(engine, seeded.mission)

    assert err.value.code == "internal_error"
    state, reason, failures, cancel_requested = _mission_row(engine, seeded.mission)
    assert (state, reason, cancel_requested) == ("running", "none", False)  # previous state
    assert _status(engine, "mission_task", "task_id", seeded.task) == "pending"  # previous rows
    assert _status(engine, "approval", "approval_id", UUID(approval)) == "pending"
    assert _event_count(engine, seeded.mission, "state_transition") == 0
    assert _event_count(engine, seeded.mission, "cancel_requested") == 0
    assert failures == 1  # written afterwards, in a separate transaction
    assert _event_count(engine, seeded.mission, "terminal_hook_failed") == 1
    assert _audit_count(engine, seeded.mission, "terminal_hook_failed") == 1
    payload = _row(
        engine,
        "SELECT CAST(payload AS text) FROM platform.mission_event "
        "WHERE mission_id = CAST(:m AS uuid) AND event_type = 'terminal_hook_failed'",
        m=str(seeded.mission),
    )[0]
    assert json.loads(payload) == {"hook": "always_raises"}  # names the hook, no payload content


def test_succeeding_hooks_run_in_order_and_commit_with_the_transition(
    engine: Engine, seeds: _Seeds, hooks: None
) -> None:
    seeded = seeds.mission(pending_approval=True)
    calls: list[tuple[str, MissionState]] = []

    def first(context: TerminalContext, verification: VerificationSummary) -> None:
        calls.append(("first", context.state))

    def second(context: TerminalContext, verification: VerificationSummary) -> None:
        calls.append(("second", context.state))

    register_terminal_hook(APP, seeded.mission_type, first)
    register_terminal_hook(APP, seeded.mission_type, second)

    result = _cancel(engine, seeded.mission)

    assert result.completed is True
    assert calls == [("first", MissionState.CANCELLED), ("second", MissionState.CANCELLED)]
    state, reason, failures, _ = _mission_row(engine, seeded.mission)
    assert (state, reason, failures) == ("cancelled", "cancelled_by_user", 0)
    assert _status(engine, "mission_task", "task_id", seeded.task) == "cancelled"
    assert _event_count(engine, seeded.mission, "state_transition") == 1
    assert _event_count(engine, seeded.mission, "terminal_hook_failed") == 0


def test_hook_that_always_raises_moves_to_needs_attention_after_the_attempt_limit_then_resume(
    engine: Engine, seeds: _Seeds, hooks: None
) -> None:
    """M20 (R26.10): the Nth consecutive failure applies M20 and ``resume`` needs no evidence."""
    seeded = seeds.mission()
    register_terminal_hook(APP, seeded.mission_type, always_raises)

    for attempt in range(1, MAX_HOOK_ATTEMPTS + 1):
        with pytest.raises(CancelError):
            _cancel(engine, seeded.mission)
        state, reason, failures, _ = _mission_row(engine, seeded.mission)
        assert failures == attempt
        if attempt < MAX_HOOK_ATTEMPTS:
            assert state == "running"

    assert (state, reason) == ("needs_attention", "terminal_hook_failed")
    assert _event_count(engine, seeded.mission, "terminal_hook_failed") == MAX_HOOK_ATTEMPTS

    _reconcile(engine, seeded.mission, ReconcileAction.RESUME)  # zero evidence_ids
    state, reason, failures, _ = _mission_row(engine, seeded.mission)
    assert state == "running" and failures == 0


def test_failing_hook_from_needs_attention_keeps_the_state_and_never_applies_m20(
    engine: Engine, seeds: _Seeds, hooks: None
) -> None:
    """R26.11: M16 from ``needs_attention`` fails, nothing moves, no M20 even past the limit."""
    seeded = seeds.mission(
        state="needs_attention", reason="unresolved_action", task_status="needs_attention",
        intent=True,
    )  # fmt: skip
    register_terminal_hook(APP, seeded.mission_type, always_raises)

    for _ in range(MAX_HOOK_ATTEMPTS + 1):
        with pytest.raises(ReconcileError) as err:
            _reconcile(engine, seeded.mission, ReconcileAction.MARK_FAILED)
        assert err.value.code == "internal_error"

    state, reason, failures, _ = _mission_row(engine, seeded.mission)
    assert (state, reason) == ("needs_attention", "unresolved_action")
    assert failures == MAX_HOOK_ATTEMPTS + 1
    assert _status(engine, "mission_task", "task_id", seeded.task) == "needs_attention"


# ------------------------------------------------------------------------------ R27 fenced factory


def _db_writing_registration(schema: str = SCHEMA) -> ToolRegistration:
    return ToolRegistration(
        name="cloud_amend_writer",
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=frozenset({"cloud.read"}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="Writes one app-schema row",
        db_writing=True,
        db_writing_schema=schema,
    )


def _tool_rows(engine: Engine) -> int:
    return int(_row(engine, f"SELECT count(*) FROM {SCHEMA}.tool_row")[0])


def _write_tool_row(session: Session, note: str) -> None:
    session.execute(text(f"SET LOCAL ROLE {ROLE}"))
    session.execute(  # unqualified: resolved through the local search_path
        text("INSERT INTO tool_row (id, note) VALUES (CAST(:i AS uuid), :n)"),
        {"i": str(uuid4()), "n": note},
    )


def test_db_writing_row_is_present_with_a_valid_lease_and_absent_after_a_reclaim(
    engine: Engine, seeds: _Seeds
) -> None:
    claim = seeds.dispatch(seeds.mission().mission)
    provider = DispatchFencedTxProvider(engine, TENANT, APP, claim)
    registration = _db_writing_registration()
    assert (
        provider.for_registration(
            registration.model_copy(update={"db_writing": False, "db_writing_schema": None})
        )
        is None
    )  # R27.2: no factory without db_writing
    factory = provider.for_registration(registration)
    assert factory is not None

    with factory() as session:
        _write_tool_row(session, "valid lease")
    assert _tool_rows(engine) == 1

    with engine.begin() as conn:  # claim_dispatch by another worker, committed before the open
        conn.execute(
            text(
                "UPDATE platform.mission_dispatch SET lease_owner = 'w-2', "
                "lease_epoch = lease_epoch + 1 WHERE dispatch_id = CAST(:d AS uuid)"
            ),
            {"d": claim.dispatch_id},
        )
    ran = False
    with pytest.raises(StaleLeaseError):
        with factory() as session:
            ran = True
            _write_tool_row(session, "must not persist")
    assert not ran
    assert _tool_rows(engine) == 1


class _Engines:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def for_app(self, app_id: str) -> Engine:
        return self._engine


class _NullSink:
    def insert(self, *args: Any) -> None: ...

    def append(self, *args: Any) -> None: ...

    def decide(self, *args: Any) -> PolicyDecision:
        return PolicyDecision(decision="deny", reason_code="unused", policy_version=1)


def test_one_provider_per_claim_is_shared_by_invoker_runner_and_broker_bundle(
    engine: Engine, seeds: _Seeds
) -> None:
    claim = seeds.dispatch(seeds.mission().mission)
    sink = _NullSink()
    services = SharedServices(
        registry=ToolRegistry(),
        mission_types={},
        runner_settings=RunnerSettings(),
        housekeeping_runtime=FakeRuntime(),
        runtime_for=lambda deps: FakeRuntime(),
        invocations_for=lambda eng, c: sink,
        events_for=lambda eng, c: sink,
        policy_for=lambda eng, c: sink,
    )
    assembler = SqlRunnerAssembler(_Engines(engine), services, "w-amend")  # type: ignore[arg-type]
    claimed = assembler.for_claim(claim, lambda: False)

    runner: Any = claimed.runner
    assert runner.invoker.fenced is claimed.fenced  # ToolInvoker
    assert runner.fenced is claimed.fenced  # WorkerRunner
    assert claimed.broker_deps.fenced is claimed.fenced  # agent-runtime bundle
    ctx = RuntimeContext(
        tenant_id=TENANT,
        app_id=APP,
        mission_id=UUID(claim.mission_id),
        task_id=uuid4(),
        actor_issuer="iss",
        actor_subject="sub",
        actor_role="member",
        correlation_id="corr-amend",
    )
    broker = claimed.broker_deps.build_broker(SimpleNamespace(), ctx)
    assert broker.fenced is claimed.fenced  # ToolBroker

    other = assembler.for_claim(claim, lambda: False)
    assert other.fenced is not claimed.fenced  # exactly one per claimed dispatch


# ------------------------------------------------------------------------------ R29.6 / R29.7


@dataclass(frozen=True)
class _ToolRef:
    name: str
    version: str


def test_events_written_through_the_agent_runtime_broker_carry_zogo_system_and_agent_runtime(
    engine: Engine, seeds: _Seeds
) -> None:
    seeded = seeds.mission()
    claim = seeds.dispatch(seeded.mission)

    @contextmanager
    def opener() -> Iterator[Session]:
        with FencedTx(engine, TENANT, APP, claim).begin() as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            yield session

    sink = LeasedEventSink(opener, TENANT, APP, actor_subject="w-amend", redactor=Redactor())
    ctx = RuntimeContext(
        tenant_id=TENANT,
        app_id=APP,
        mission_id=seeded.mission,
        task_id=seeded.task,
        actor_issuer=OWNER.issuer,
        actor_subject=OWNER.subject,
        actor_role="member",
        correlation_id="corr-amend",
    )
    cfg = SimpleNamespace(tool_allowlist=frozenset({_ToolRef("known", "1")}))
    events = sink.for_runtime(ctx.mission_id, ctx.correlation_id)  # agent-runtime EventSink port
    broker = ToolBroker(cfg=cfg, ctx=ctx, registry=ToolRegistry(), events=events)

    result = asyncio.run(broker.call("not_allowlisted", "1", {}))

    assert result.status == "error"
    row = _row(
        engine,
        "SELECT actor_issuer, actor, actor_kind FROM platform.mission_event "
        "WHERE mission_id = CAST(:m AS uuid) AND event_type = 'tool_denied'",
        m=str(seeded.mission),
    )
    assert row == ("zogo-system", "w-amend", "agent_runtime")
    # the requester stays on the mission and in the runtime context, never on the event actor
    assert _row(
        engine,
        "SELECT actor_issuer, actor_subject FROM platform.mission "
        "WHERE mission_id = CAST(:m AS uuid)",
        m=str(seeded.mission),
    ) == (OWNER.issuer, OWNER.subject)
    assert ActorIdentity("zogo-system", "w-amend").issuer == row[0]


# ------------------------------------------------------------------------------ R25 self-check


@dataclass(frozen=True)
class _Settings:
    approval_ttl_seconds: int


class _Adapter:
    def __init__(self, name: str, permissions: frozenset[str]) -> None:
        self.name = name
        self.version = "1"
        self.permissions = permissions
        self.calls = 0

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo/x", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.calls += 1
        return ToolResult(outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={})


class _Recorder:
    def __init__(self) -> None:
        self.rows: list[dict[str, object]] = []
        self.events: list[tuple[str, dict[str, object]]] = []

    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        self.rows.append(row)

    def append(
        self, mission_id: UUID, event_type: str, correlation_id: str, payload: dict[str, object]
    ) -> None:
        self.events.append((event_type, payload))

    def decide(self, *args: Any) -> PolicyDecision:
        raise AssertionError("a disabled tool must be refused before any policy call")

    def for_registration(self, registration: object) -> None:
        return None


def test_mandatory_approval_tool_is_disabled_by_the_self_check_and_never_runs(
    engine: Engine,
) -> None:
    registry = ToolRegistry()
    adapter = _Adapter("cloud_amend_publish", frozenset({"cloud.read"}))
    registration = ToolRegistration(
        name=adapter.name,
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=adapter.permissions,
        sensitivity=Sensitivity.READ,  # mandatory approval holds for a read tool too
        idempotent_safe=True,
        description="Publishes a notice",
        approval_mandatory=True,
    )
    registry.register(registration, adapter)
    key = (adapter.name, "1")
    allowlists = {"publish_mission": frozenset({key}), "other_mission": frozenset()}

    healthy = policy_startup_checks(
        registry, NoStartupRules(), _Settings(900), mission_type_allowlists=allowlists, environ={}
    )
    assert healthy.disabled_tools == frozenset()

    def regressed(*args: Any, **kwargs: Any) -> PolicyDecision:  # an evaluator that lets it through
        return PolicyDecision(decision="allow", reason_code="regressed", policy_version=1)

    report = policy_startup_checks(
        registry,
        NoStartupRules(),
        _Settings(900),
        mission_type_allowlists=allowlists,
        evaluator=regressed,
        environ={},
    )
    assert report.disabled_tools == frozenset({key})
    assert report.is_mission_type_available("publish_mission") is False  # route maps to 503
    assert report.is_mission_type_available("other_mission") is True

    recorder = _Recorder()
    invoker = ToolInvoker(registry, recorder, recorder, recorder, recorder, disabled=report)
    scope = InvocationScope(
        TENANT, APP, uuid4(), uuid4(), None, "iss", "sub", "member", "corr-amend",
        frozenset({key}), frozenset({"cloud.read"}),
    )  # fmt: skip
    for _ in range(2):
        outcome = asyncio.run(invoker.call(scope, adapter.name, "1", {}))
        assert (outcome.status, outcome.error_code) == ("denied", "tool_disabled_selfcheck")
    assert adapter.calls == 0
    assert [(r["status"], r["error_code"]) for r in recorder.rows] == [
        ("denied", "tool_disabled_selfcheck")
    ] * 2


# ------------------------------------------------------------------------------ approvals


@contextmanager
def _txn(engine: Engine) -> Iterator[Connection]:
    conn = engine.connect()
    trans = conn.begin()
    try:
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _enter(conn: Connection, app: str) -> None:
    """Switch to the app role and scope with transaction-local settings only."""
    conn.exec_driver_sql("RESET ROLE")
    conn.execute(
        text("SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"),
        {"t": str(TENANT), "a": app},
    )
    conn.exec_driver_sql(f"SET LOCAL ROLE zogo_app_{app}")


def _approval_actor(identity: IdentityKey, role: str = "admin") -> ApprovalActor:
    return ApprovalActor(identity, role, "user", "corr-amend")


def _request_approval(
    tx: SqlApprovalTx,
    mission: UUID,
    task: UUID,
    requester: IdentityKey,
    *,
    app: str = APP,
    tool: str = "cloud_restart",
    ttl: int = 900,
    allow_self: bool = False,
) -> ApprovalRecord:
    ah = ActionHashInput(
        str(TENANT), app, str(mission), tool, "1", "repo/x", "create",
        {"title": "t"}, f"{mission}:{task}:0",
    )  # fmt: skip
    decision = PolicyDecision(
        decision="require_approval",
        reason_code="approval_mandatory",
        policy_version=1,
        approval_ttl_seconds=ttl,
        allow_self_approval=allow_self,
    )
    return ApprovalService().request(
        tx,
        MissionRef(mission, TENANT, app, requester, "corr-amend"),
        task,
        decision,
        ah,
        "Create issue",
        NOW,
        _approval_actor(requester, "member"),
    )


def _state(conn: Connection, mission: UUID) -> str:
    return str(
        conn.execute(
            text("SELECT CAST(state AS text) FROM platform.mission WHERE mission_id = :m"),
            {"m": mission},
        ).scalar_one()
    )


def test_same_subject_from_two_issuers_is_two_identities_for_self_approval(
    engine: Engine,
) -> None:
    alice_a, alice_b = IdentityKey("iss-a", "alice"), IdentityKey("iss-b", "alice")
    svc = ApprovalService()
    with _txn(engine) as conn:
        first = _insert_mission(conn, TENANT, APP, actor=alice_a)
        second = _insert_mission(conn, TENANT, APP, actor=alice_a)
        third = _insert_mission(conn, TENANT, APP, actor=alice_a)
        _enter(conn, APP)
        tx = SqlApprovalTx(Session(bind=conn), TENANT, APP, Redactor())

        # same subject, other issuer: a different identity, so approval is allowed
        other_issuer = _request_approval(tx, *first, alice_a)
        assert (
            svc.decide(
                tx, _approval_actor(alice_b), other_issuer.approval_id, "approve", "ok", NOW
            ).code
            == "ok"
        )
        stored = tx.get_approval(other_issuer.approval_id)
        assert stored is not None
        assert stored.requester == alice_a and stored.approver == alice_b
        issuer = conn.execute(
            text(
                "SELECT actor_issuer FROM platform.audit_event WHERE mission_id = :m "
                "AND action = 'approval_decided'"
            ),
            {"m": first[0]},
        ).scalar_one()
        assert issuer == "iss-b"

        # same issuer and subject, allow_self_approval false: refused, nothing decided
        own = _request_approval(tx, *second, alice_a)
        refused = svc.decide(tx, _approval_actor(alice_a), own.approval_id, "approve", "me", NOW)
        assert refused.code == "self_approval_forbidden"
        pending = tx.get_approval(own.approval_id)
        assert pending is not None and pending.status == "pending" and pending.approver is None
        assert _state(conn, second[0]) == "awaiting_approval"

        # the stored allow_self_approval of the decision lets the same identity approve
        allowed = _request_approval(tx, *third, alice_a, allow_self=True)
        assert (
            svc.decide(tx, _approval_actor(alice_a), allowed.approval_id, "approve", "me", NOW).code
            == "ok"
        )


def test_own_mission_cancel_check_compares_issuer_and_subject(
    engine: Engine, seeds: _Seeds, hooks: None
) -> None:
    seeded = seeds.mission(actor=IdentityKey("iss-a", "alice"))

    with pytest.raises(CancelError) as err:  # same subject, other issuer: not the requester
        _cancel(engine, seeded.mission, IdentityKey("iss-b", "alice"), "member")
    assert err.value.code == "forbidden"
    assert _mission_row(engine, seeded.mission)[0] == "running"

    result = _cancel(engine, seeded.mission, IdentityKey("iss-a", "alice"), "member")
    assert result.completed is True


# ------------------------------------------------------------------------------ per-app TTL


class _AllRules:
    """Startup rule source over every stored rule of the demo tenant (migration role)."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def load_all_rules(self) -> list[PolicyRule]:
        rows = self._conn.execute(
            text(
                "SELECT CAST(rule_id AS text), app_id, approval_ttl_seconds, "
                "CAST(definition AS text) FROM platform.policy_rule "
                "WHERE tenant_id = CAST(:t AS uuid)"
            ),
            {"t": str(TENANT)},
        ).all()
        parsed = (parse_rule(r[0], r[1], int(r[2]), json.loads(r[3])) for r in rows)
        return [rule for rule in parsed if rule is not None]


def _insert_rule(conn: Connection, app: str, tool: str, ttl: int) -> UUID:
    rule = uuid4()
    conn.execute(
        text(
            "INSERT INTO platform.policy_rule (rule_id, tenant_id, app_id, approval_ttl_seconds, "
            "definition) VALUES (CAST(:r AS uuid), CAST(:t AS uuid), :a, :ttl, CAST(:d AS json))"
        ),
        {
            "r": str(rule),
            "t": str(TENANT),
            "a": app,
            "ttl": ttl,
            "d": json.dumps({"effect": "allow", "tool_name": tool, "approval_mandatory": True}),
        },
    )
    return rule


def _mandatory_tool(name: str, sensitivity: Sensitivity, permission: str) -> ToolRegistration:
    return ToolRegistration(
        name=name,
        version="1",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        permissions=frozenset({permission}),
        sensitivity=sensitivity,
        idempotent_safe=False,
        description="Mandatory approval tool",
        approval_mandatory=True,
    )


def _evaluate(
    conn: Connection,
    app: str,
    registration: ToolRegistration,
    mission: UUID,
    task: UUID,
    settings: _Settings,
    environ: dict[str, str],
    quarantined: frozenset[str],
) -> PolicyDecision:
    session = Session(bind=conn)
    service = PolicyService(
        TENANT,
        app,
        SqlPolicyRuleSource(session, TENANT, app),
        SqlPolicyDecisionSink(session, TENANT, app),
        settings,
        environ,
        quarantined,
    )
    context = ActionContext(
        tenant_id=TENANT,
        app_id=app,
        actor_issuer="iss",
        actor_subject="sub",
        actor_role="member",
        mission_id=mission,
        tool_name=registration.name,
        tool_version="1",
        resource="repo/x",
        operation="write",
    )
    return service.evaluate(context, registration, registration.permissions, "corr-amend", task)


def test_per_app_ttl_expires_home_at_300_and_cloud_at_900_and_quarantines_a_600_home_rule(
    engine: Engine,
) -> None:
    settings = _Settings(900)  # ZOGO_APPROVAL_TTL_SECONDS=900
    environ = {"ZOGO_APPROVAL_TTL_SECONDS_HOME": "300"}
    cloud_tool, home_tool, home_lock = (
        f"amend_{uuid4().hex[:8]}_{suffix}" for suffix in ("cloud", "valve", "lock")
    )
    with _txn(engine) as conn:
        cloud_m, cloud_t = _insert_mission(conn, TENANT, "cloud", tool_name=cloud_tool)
        home_m, home_t = _insert_mission(conn, TENANT, "home", tool_name=home_tool)
        lock_m, lock_t = _insert_mission(conn, TENANT, "home", tool_name=home_lock)
        cloud_rule = _insert_rule(conn, "cloud", cloud_tool, 900)
        home_rule = _insert_rule(conn, "home", home_tool, 300)
        home_bad = _insert_rule(conn, "home", home_lock, 600)

        registry = ToolRegistry()
        cloud_reg = _mandatory_tool(cloud_tool, Sensitivity.PRODUCTION_CHANGE, "cloud.write")
        home_reg = _mandatory_tool(home_tool, Sensitivity.DEVICE_ACTUATION, "home.write")
        lock_reg = _mandatory_tool(home_lock, Sensitivity.DEVICE_ACTUATION, "home.write")
        for registration in (cloud_reg, home_reg, lock_reg):
            registry.register(registration, _Adapter(registration.name, registration.permissions))
        report = policy_startup_checks(registry, _AllRules(conn), settings, environ=environ)
        mine = {str(cloud_rule), str(home_rule), str(home_bad)}
        assert report.quarantined_rules & mine == {str(home_bad)}
        assert report.disabled_tools == frozenset()

        svc = ApprovalService()
        quarantined = report.quarantined_rules
        _enter(conn, "cloud")
        cloud_decision = _evaluate(
            conn, "cloud", cloud_reg, cloud_m, cloud_t, settings, environ, quarantined
        )
        assert (cloud_decision.decision, cloud_decision.approval_ttl_seconds) == (
            "require_approval",
            900,
        )
        cloud_tx = SqlApprovalTx(Session(bind=conn), TENANT, "cloud", Redactor())
        cloud_rec = _request_approval(cloud_tx, cloud_m, cloud_t, OWNER, tool=cloud_tool, ttl=900)

        _enter(conn, "home")
        home_decision = _evaluate(
            conn, "home", home_reg, home_m, home_t, settings, environ, quarantined
        )
        assert (home_decision.decision, home_decision.approval_ttl_seconds) == (
            "require_approval",
            300,
        )
        home_tx = SqlApprovalTx(Session(bind=conn), TENANT, "home", Redactor())
        home_rec = _request_approval(
            home_tx, home_m, home_t, OWNER, app="home", tool=home_tool, ttl=300
        )
        assert cloud_rec.expires_at - NOW == timedelta(seconds=900)
        assert home_rec.expires_at - NOW == timedelta(seconds=300)

        denied = _evaluate(conn, "home", lock_reg, lock_m, lock_t, settings, environ, quarantined)
        assert (denied.decision, denied.reason_code) == ("deny", "approval_ttl_mismatch")
        conn.exec_driver_sql("RESET ROLE")
        stored = conn.execute(
            text(
                "SELECT CAST(decision AS text), CAST(reason_code AS text) "
                "FROM platform.policy_decision WHERE mission_id = CAST(:m AS uuid)"
            ),
            {"m": str(lock_m)},
        ).one()
        assert tuple(stored) == ("deny", "approval_ttl_mismatch")

        sweeper = ApprovalActor(IdentityKey("zogo-system", "w1"), "system", "system", "sweep")
        at_301 = NOW + timedelta(seconds=301)
        _enter(conn, "home")
        expired_home = {r.approval_id for r in svc.expire_due(home_tx, at_301, sweeper)}
        _enter(conn, "cloud")
        expired_cloud = {r.approval_id for r in svc.expire_due(cloud_tx, at_301, sweeper)}
        assert home_rec.approval_id in expired_home
        assert cloud_rec.approval_id not in expired_cloud  # still valid at 301 s
        conn.exec_driver_sql("RESET ROLE")
        assert _state(conn, home_m) == "failed" and _state(conn, cloud_m) == "awaiting_approval"

        _enter(conn, "cloud")
        at_901 = NOW + timedelta(seconds=901)
        assert cloud_rec.approval_id in {
            r.approval_id for r in svc.expire_due(cloud_tx, at_901, sweeper)
        }
        conn.exec_driver_sql("RESET ROLE")
        assert _state(conn, cloud_m) == "failed"
