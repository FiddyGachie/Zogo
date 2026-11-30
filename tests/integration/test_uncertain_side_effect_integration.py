"""Uncertain-side-effect tests against a real database (task 15.4, R13 to R15). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The worker, the action store and the reconcile service run on a second engine whose
every transaction starts with ``SET LOCAL ROLE zogo_app_cloud``, so RLS and column grants apply.
``SET LOCAL`` and ``set_config(..., true)`` are transaction-scoped, so the tests work behind the
Supabase transaction pooler. Ids are bound as text and cast in SQL.

The mission runs through the real ``SqlRunnerAssembler`` (``WorkerRunner`` + ``ActionExecutor`` +
``SqlActionStore``) with a counting ``FakeProvider``. Membership is stubbed. A lease expiry is
simulated by moving the dispatch row to a new owner and epoch.

The in-flight cancel test seeds a running, unleased mission with an ``intended`` intent, cancels
through ``SqlMissionCanceller`` (a real ``MissionService.cancel``) and then runs the real
``WorkerRunner.housekeeping`` over ``housekeeping_runner_store`` with a fake clock. It also needs a
``tenant`` and a ``membership`` row (the cancel role comes from ``memberships_for_subject``).

Rows are committed under a random tenant and removed in teardown, except the append-only
``mission_event`` and ``audit_event`` rows, and the ``tenant`` and ``membership`` rows of the cancel
test (``audit_event`` references the tenant). Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.runtime import FakeRuntime
from agent_runtime.schemas.request_result import AgentResult
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.domain.reconcile import ReconcileAction, retry_key, state_digest
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SqlActionStore, leased_action_store
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.repositories.reconcile_tx import SqlMissionCanceller, SqlReconcileTx
from mission_core.repositories.runner_store import housekeeping_runner_store
from mission_core.services.action_executor import (
    ActionExecutor,
    FakeProvider,
    idempotency_key,
)
from mission_core.services.cancel_ports import CancelActor, CancelCommand, CancelError
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileTx,
)
from mission_core.services.runner_ports import MissionTypeConfig, RunnerSettings, RunResult
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner
from model_gateway.interfaces import Usage
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, event, text
from zogo_api.errors import ERROR_STATUS
from zogo_worker.assembler import SharedServices, SqlRunnerAssembler

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
MISSION_TYPE = "reference_restart"
TOOL = ("cloud_restart", "1")
EXPECTED = {"applied": True, "operation": "restart"}
ACTOR = ReconcileActor(IdentityKey("iss", "ada"), "corr-r")
_ROW_TABLES = (
    "evidence_item",
    "action_receipt",
    "action_intent",
    "approval",
    "agent_run",
    "mission_task_dependency",
    "mission_task",
    "mission_dispatch",
    "mission",
)


# --------------------------------------------------------------------------- local helpers


class _Store(SqlActionStore):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


class _Policy:
    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        return PolicyDecision(decision="allow", reason_code="test", policy_version=1)


class _Sink:
    def insert(self, *args: Any) -> None: ...

    def append(self, *args: Any) -> None: ...

    def decide(self, *args: Any) -> PolicyDecision:
        return PolicyDecision(decision="allow", reason_code="it", policy_version=1)


class _Engines:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def for_app(self, app_id: str) -> Engine:
        return self._engine


class _Adapter:
    name, version, permissions = TOOL[0], TOOL[1], frozenset({"cloud.write"})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return f"service/{arguments['name']}", "restart"

    async def execute(self, context: Any, payload: dict[str, object]) -> Any:
        raise AssertionError("a write must go through the ActionExecutor provider")


class _ReconTx(SqlReconcileTx):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "admin"


@dataclass(frozen=True)
class _Rig:
    admin: Engine
    app: Engine
    tenant: UUID
    mission: UUID
    task: UUID
    dispatch: UUID
    provider: FakeProvider


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolRegistration(
            name=TOOL[0],
            version=TOOL[1],
            input_schema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
            output_schema={"type": "object"},
            permissions=frozenset({"cloud.write"}),
            sensitivity=Sensitivity.PRODUCTION_CHANGE,
            idempotent_safe=False,
            description="Restart a service",
        ),
        _Adapter(),
    )
    return registry


def _plan() -> AgentResult:
    return AgentResult(
        run_id=uuid4(),
        outcome="completed",
        output={
            "tasks": [
                {
                    "name": "restart",
                    "tool_name": TOOL[0],
                    "tool_version": TOOL[1],
                    "input": {"name": "api"},
                    "depends_on": [],
                }
            ]
        },
        usage=Usage(tokens_in=1, tokens_out=1, cost_micro_usd=0, usage_source="estimated"),
        steps=0,
        tool_calls=0,
        repair_attempts=0,
        model_profile_used="fake",
    )


def _make_rig(admin: Engine, app: Engine, fail_with: str | None) -> _Rig:
    tenant = new_demo_tenant(admin)
    mission, dispatch = uuid4(), uuid4()
    with admin.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, :type, 'restart a service', 'queued', 'none', 'iss', "
                "'sub', 'corr-unc', :key, 'hash', now() + interval '1 day')"
            ),
            {
                "m": str(mission),
                "t": str(tenant),
                "a": APP,
                "type": MISSION_TYPE,
                "key": uuid4().hex,
            },
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id, lease_owner, lease_epoch, lease_expires_at) VALUES "
                "(CAST(:d AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, 'w-1', 1, "
                "now() + interval '1 hour')"
            ),
            {"d": str(dispatch), "m": str(mission), "t": str(tenant), "a": APP},
        )
    provider = FakeProvider(fail_with=fail_with)  # type: ignore[arg-type]
    return _Rig(admin, app, tenant, mission, uuid4(), dispatch, provider)


def _run(rig: _Rig, runtime: FakeRuntime, epoch: int, owner: str) -> RunResult:
    """Run the mission once under the given lease (epoch and owner already on the row)."""

    registry = _registry()
    sink = _Sink()

    def executor_for(engine: Engine, claim: DispatchClaim, fenced: Any) -> ActionExecutor:
        base = leased_action_store(engine, rig.tenant, APP, claim)
        store = _Store(base._opener, rig.tenant, APP)  # noqa: SLF001 - reuse the fenced opener
        return ActionExecutor(registry, {TOOL: rig.provider}, _Policy(), store, fenced)

    services = SharedServices(
        registry=registry,
        mission_types={
            MISSION_TYPE: MissionTypeConfig(frozenset({TOOL}), frozenset({"cloud.write"}))
        },
        runner_settings=RunnerSettings(),
        housekeeping_runtime=FakeRuntime(),
        runtime_for=lambda deps: runtime,
        invocations_for=lambda engine, claim: sink,
        events_for=lambda engine, claim: sink,
        policy_for=lambda engine, claim: sink,
        executor_for=executor_for,
    )
    assembler = SqlRunnerAssembler(_Engines(rig.app), services, owner)  # type: ignore[arg-type]
    claim = DispatchClaim(
        str(rig.dispatch), str(rig.mission), str(rig.tenant), APP, epoch, owner, None
    )
    wiring = assembler.for_claim(claim, lambda: False)
    worker_claim = WorkerClaim(
        tenant_id=str(rig.tenant),
        app_id=APP,
        mission_id=str(rig.mission),
        dispatch_id=str(rig.dispatch),
        correlation_id="corr-unc",
        worker_id=owner,
    )
    return asyncio.run(wiring.runner.run(worker_claim))


def _new_lease(rig: _Rig, epoch: int, owner: str) -> None:
    """Simulate lease expiry and a reclaim by another worker."""

    with rig.admin.begin() as conn:
        conn.execute(
            text(
                "UPDATE platform.mission_dispatch SET lease_owner = :o, lease_epoch = :e, "
                "lease_expires_at = now() + interval '1 hour' "
                "WHERE dispatch_id = CAST(:d AS uuid)"
            ),
            {"o": owner, "e": epoch, "d": str(rig.dispatch)},
        )


def _one(engine: Engine, sql: str, **params: object) -> Any:
    with engine.connect() as conn:
        value = conn.execute(text(sql), params).scalar_one()
        conn.rollback()
    return value


def _mission_state(rig: _Rig) -> str:
    return str(
        _one(
            rig.admin,
            "SELECT state FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=str(rig.mission),
        )
    )


def _task_status(rig: _Rig) -> str:
    return str(
        _one(
            rig.admin,
            "SELECT status FROM platform.mission_task WHERE mission_id = CAST(:m AS uuid)",
            m=str(rig.mission),
        )
    )


def _intent_status(rig: _Rig) -> str:
    return str(
        _one(
            rig.admin,
            "SELECT status FROM platform.action_intent WHERE mission_id = CAST(:m AS uuid) "
            "ORDER BY created_at DESC LIMIT 1",
            m=str(rig.mission),
        )
    )


def _intent_id(rig: _Rig) -> UUID:
    return UUID(
        str(
            _one(
                rig.admin,
                "SELECT CAST(intent_id AS text) FROM platform.action_intent "
                "WHERE mission_id = CAST(:m AS uuid) ORDER BY created_at DESC LIMIT 1",
                m=str(rig.mission),
            )
        )
    )


def _evidence(rig: _Rig, intent: UUID, *, applied: bool, label: str = "observed") -> UUID:
    evidence_id = uuid4()
    observed = EXPECTED if applied else {"applied": False}
    with rig.admin.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.evidence_item (evidence_id, tenant_id, app_id, mission_id, "
                "label, source, locator, checksum, provenance) VALUES (CAST(:e AS uuid), "
                "CAST(:t AS uuid), :a, CAST(:m AS uuid), :l, 'operator', 'svc/api', :c, "
                "CAST(:p AS json))"
            ),
            {
                "e": str(evidence_id),
                "t": str(rig.tenant),
                "a": APP,
                "m": str(rig.mission),
                "l": label,
                "c": "c" * 64,
                "p": json.dumps(
                    {"intent_id": str(intent), "observed_sha256": state_digest(observed)}
                ),
            },
        )
    return evidence_id


def _reconcile(rig: _Rig, action: ReconcileAction, evidence: tuple[UUID, ...] = ()) -> object:
    @contextmanager
    def opener() -> Iterator[ReconcileTx]:
        with scoped_transaction(rig.app, rig.tenant, APP) as session:
            yield _ReconTx(session, rig.tenant, APP)

    opener_typed: Callable[[], AbstractContextManager[ReconcileTx]] = opener
    return MissionService().reconcile(
        opener_typed, ACTOR, rig.mission, ReconcileCommand(action, "checked by operator", evidence)
    )


def _audit_count(rig: _Rig, action: str) -> int:
    return int(
        _one(
            rig.admin,
            "SELECT count(*) FROM platform.audit_event WHERE mission_id = CAST(:m AS uuid) "
            "AND action = :a",
            m=str(rig.mission),
            a=action,
        )
    )


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def engines() -> Iterator[tuple[Engine, Engine]]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    admin = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True
    )
    app = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)

    @event.listens_for(app, "begin")
    def _as_app_role(conn: Any) -> None:
        conn.exec_driver_sql(f"SET LOCAL ROLE {ROLE}")

    try:
        yield admin, app
    finally:
        app.dispose()
        admin.dispose()


@pytest.fixture
def made(engines: tuple[Engine, Engine]) -> Iterator[list[_Rig]]:
    rigs: list[_Rig] = []
    try:
        yield rigs
    finally:
        admin, _ = engines
        with admin.begin() as conn:
            for rig in rigs:
                for table in _ROW_TABLES:
                    conn.execute(
                        text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                        {"t": str(rig.tenant)},
                    )


def _build(engines: tuple[Engine, Engine], made: list[_Rig], fail_with: str | None) -> _Rig:
    rig = _make_rig(engines[0], engines[1], fail_with)
    made.append(rig)
    return rig


def _unresolved(engines: tuple[Engine, Engine], made: list[_Rig], fail_with: str) -> _Rig:
    rig = _build(engines, made, fail_with)
    result = _run(rig, FakeRuntime([_plan()]), 1, "w-1")
    assert result.outcome == "needs_attention"
    return rig


# --------------------------------------------------------------------------- tests


@pytest.mark.parametrize("failure", ["timeout", "5xx"])
def test_timeout_or_5xx_leaves_the_intent_unresolved_and_is_never_retried(
    engines: tuple[Engine, Engine], made: list[_Rig], failure: str
) -> None:
    rig = _unresolved(engines, made, failure)
    base = idempotency_key(
        rig.mission,
        UUID(
            _one(
                rig.admin,
                "SELECT CAST(task_id AS text) FROM platform.mission_task "
                "WHERE mission_id = CAST(:m AS uuid)",
                m=str(rig.mission),
            )
        ),
    )
    assert _intent_status(rig) == "unresolved"
    assert _mission_state(rig) == "needs_attention"
    assert _task_status(rig) == "needs_attention"
    assert rig.provider.keys == [base]
    # Lease expiry and reclaim by another worker: no automatic exit, no second call.
    _new_lease(rig, 2, "w-2")
    again = _run(rig, FakeRuntime(), 2, "w-2")
    assert again.outcome == "needs_attention"
    assert _mission_state(rig) == "needs_attention"
    assert _intent_status(rig) == "unresolved"
    assert len(rig.provider.calls) == 1


def test_definitive_error_before_the_call_is_confirmed_not_applied(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _build(engines, made, "definitive")
    _run(rig, FakeRuntime([_plan()]), 1, "w-1")
    assert rig.provider.calls == []
    assert _intent_status(rig) == "confirmed_not_applied"
    assert _mission_state(rig) != "needs_attention"
    assert _task_status(rig) == "failed"


def test_resume_with_observed_evidence_makes_exactly_one_more_call_on_the_r1_key(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _unresolved(engines, made, "timeout")
    intent = _intent_id(rig)
    evidence = _evidence(rig, intent, applied=False)
    base = rig.provider.keys[0]
    _reconcile(rig, ReconcileAction.RESUME, (evidence,))
    assert _mission_state(rig) == "running"
    assert _intent_status(rig) == "confirmed_not_applied"
    assert len(rig.provider.calls) == 1  # reconcile itself calls nothing
    assert _audit_count(rig, "reconciled") == 1

    rig.provider.fail_with = None
    _new_lease(rig, 3, "w-3")
    _run(rig, FakeRuntime(), 3, "w-3")
    assert rig.provider.keys == [base, retry_key(base, 1)]
    assert rig.provider.keys[1].endswith(":r1")
    assert _task_status(rig) == "succeeded"
    assert _mission_state(rig) == "verifying"  # never reported succeeded without verification


def test_confirm_applied_without_observed_evidence_is_refused_with_422(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _unresolved(engines, made, "timeout")
    intent = _intent_id(rig)
    with pytest.raises(ReconcileError) as none_given:
        _reconcile(rig, ReconcileAction.CONFIRM_APPLIED)
    assert none_given.value.code == "reconciliation_evidence_required"
    assert ERROR_STATUS[none_given.value.code] == 422
    wrong = _evidence(rig, intent, applied=False)  # observed, but the effect is absent
    reported = _evidence(rig, intent, applied=True, label="reported")  # not observed
    for ev in (wrong, reported):
        with pytest.raises(ReconcileError) as refused:
            _reconcile(rig, ReconcileAction.CONFIRM_APPLIED, (ev,))
        assert refused.value.code == "reconciliation_evidence_required"
    assert _mission_state(rig) == "needs_attention"
    assert _intent_status(rig) == "unresolved"
    assert len(rig.provider.calls) == 1


def test_confirm_applied_with_observed_evidence_moves_to_verifying_without_a_call(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _unresolved(engines, made, "timeout")
    good = _evidence(rig, _intent_id(rig), applied=True)
    _reconcile(rig, ReconcileAction.CONFIRM_APPLIED, (good,))
    assert _mission_state(rig) == "verifying"
    assert _intent_status(rig) == "confirmed_applied"
    assert len(rig.provider.calls) == 1


def test_mark_failed_is_applied_and_audited(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _unresolved(engines, made, "5xx")
    _reconcile(rig, ReconcileAction.MARK_FAILED)
    assert _mission_state(rig) == "failed"
    assert _audit_count(rig, "reconciled") == 1
    assert len(rig.provider.calls) == 1


def test_cancel_is_applied_and_audited(engines: tuple[Engine, Engine], made: list[_Rig]) -> None:
    rig = _unresolved(engines, made, "timeout")
    _reconcile(rig, ReconcileAction.CANCEL)
    assert _mission_state(rig) == "cancelled"
    assert _audit_count(rig, "reconciled") == 1
    assert len(rig.provider.calls) == 1


def test_definitive_error_is_not_retried_because_a_write_tool_is_not_idempotent_safe(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    """``WorkerRunner._task_failed`` treats the failure as retryable, and ``retry_decision``
    refuses: the persisted task has ``idempotent_safe = false`` (a write tool). So the task fails
    at once, with one attempt, no ``task_retry`` event and no provider call."""

    rig = _build(engines, made, "definitive")
    _run(rig, FakeRuntime([_plan()]), 1, "w-1")
    task_flag = _one(
        rig.admin,
        "SELECT idempotent_safe FROM platform.mission_task WHERE mission_id = CAST(:m AS uuid)",
        m=str(rig.mission),
    )
    assert task_flag is False
    assert (
        _one(
            rig.admin,
            "SELECT attempt_count FROM platform.mission_task WHERE mission_id = CAST(:m AS uuid)",
            m=str(rig.mission),
        )
        == 1
    )
    assert _task_status(rig) == "failed"
    assert _event_count(rig, "task_retry") == 0
    assert _event_count(rig, "task_failed") == 1
    assert (
        _one(
            rig.admin,
            "SELECT payload->>'error_code' FROM platform.mission_event "
            "WHERE mission_id = CAST(:m AS uuid) AND event_type = 'task_failed'",
            m=str(rig.mission),
        )
        == "action_not_applied"
    )
    assert _intent_status(rig) == "confirmed_not_applied"
    assert _mission_state(rig) == "failed"  # M8 task_failed, not needs_attention
    assert rig.provider.calls == []
    assert rig.provider.reads == 0


def _event_count(rig: _Rig, event_type: str) -> int:
    return int(
        _one(
            rig.admin,
            "SELECT count(*) FROM platform.mission_event WHERE mission_id = CAST(:m AS uuid) "
            "AND event_type = :t",
            m=str(rig.mission),
            t=event_type,
        )
    )


def _seed_in_flight(admin: Engine, app: Engine) -> _Rig:
    """A running mission, expired lease, one ``intended`` intent, and a member who may cancel."""

    tenant = new_demo_tenant(admin)
    mission, dispatch, task, intent = uuid4(), uuid4(), uuid4(), uuid4()
    with admin.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.membership (id, tenant_id, subject, issuer, role) VALUES "
                "(CAST(:i AS uuid), CAST(:t AS uuid), 'sub', 'iss', 'member')"
            ),
            {"i": str(uuid4()), "t": str(tenant)},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, :type, 'restart a service', 'running', 'none', 'iss', "
                "'sub', 'corr-cancel', :key, 'hash', now() + interval '1 day')"
            ),
            {
                "m": str(mission),
                "t": str(tenant),
                "a": APP,
                "type": MISSION_TYPE,
                "key": uuid4().hex,
            },
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id, lease_owner, lease_epoch, lease_expires_at) VALUES "
                "(CAST(:d AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, 'w-1', 1, "
                "now() - interval '1 minute')"
            ),
            {"d": str(dispatch), "m": str(mission), "t": str(tenant), "a": APP},
        )
        conn.execute(
            text(
                "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, mission_id, "
                "task_id, idempotency_key, action_hash, target, operation, status) VALUES "
                "(CAST(:i AS uuid), CAST(:t AS uuid), :a, CAST(:m AS uuid), CAST(:k AS uuid), "
                "'key-in-flight', 'hash', 'service/api', 'restart', 'intended')"
            ),
            {
                "i": str(intent),
                "t": str(tenant),
                "a": APP,
                "m": str(mission),
                "k": str(task),
            },
        )
    return _Rig(admin, app, tenant, mission, task, dispatch, FakeProvider())


def _state_reason(rig: _Rig) -> str:
    return str(
        _one(
            rig.admin,
            "SELECT state_reason FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=str(rig.mission),
        )
    )


def test_cancel_with_an_in_flight_intent_is_accepted_then_m9_after_the_grace_with_no_call(
    engines: tuple[Engine, Engine], made: list[_Rig]
) -> None:
    rig = _seed_in_flight(engines[0], engines[1])
    made.append(rig)
    actor = CancelActor(IdentityKey("iss", "sub"), "corr-cancel")
    canceller = SqlMissionCanceller(rig.app, MissionService())

    result = canceller.cancel(rig.tenant, APP, actor, rig.mission, CancelCommand("operator asked"))
    assert result.completed is False  # the route answers 202 for this value
    assert result.cancel_requested is True
    assert result.state.value == "running"
    assert _mission_state(rig) == "running"
    assert _intent_status(rig) == "intended"
    assert _audit_count(rig, "cancel_requested") == 1

    requested_at: datetime = _one(
        rig.admin,
        "SELECT cancel_requested_at FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        m=str(rig.mission),
    )
    grace = 60
    now = {"value": requested_at + timedelta(seconds=grace - 1)}  # fake clock, inside the grace
    store = housekeeping_runner_store(rig.app, rig.tenant, APP)
    runner = WorkerRunner(
        FakeRuntime([]),
        object(),
        store=store,
        settings=RunnerSettings(cancel_grace_seconds=grace),
        clock=lambda: now["value"],
    )
    assert runner.housekeeping() == []  # inside the grace nothing changes
    assert _mission_state(rig) == "running"

    now["value"] = requested_at + timedelta(seconds=grace)
    assert runner.housekeeping() == [(str(rig.mission), "M9")]
    assert _mission_state(rig) == "needs_attention"
    assert _state_reason(rig) == "cancel_with_unresolved_action"
    assert _intent_status(rig) == "intended"  # kept for reconciliation, never guessed
    assert (
        _one(
            rig.admin,
            "SELECT count(*) FROM platform.action_receipt WHERE tenant_id = CAST(:t AS uuid)",
            t=str(rig.tenant),
        )
        == 0
    )
    assert rig.provider.calls == []
    assert rig.provider.reads == 0

    # needs_attention is left alone by housekeeping and a second cancel needs reconciliation.
    assert runner.housekeeping() == []
    with pytest.raises(CancelError) as refused:
        canceller.cancel(rig.tenant, APP, actor, rig.mission, CancelCommand())
    assert refused.value.code == "reconciliation_required"
