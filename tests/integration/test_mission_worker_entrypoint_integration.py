"""One claimed dispatch run end to end through the worker poller (task 6.4).

The USER runs this; the author did not (no database connection was made). It needs
``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role, as in test_mission_fenced_tx_integration).
Every transaction switches to ``zogo_app_cloud`` with ``SET LOCAL ROLE`` so claim, heartbeat,
release, the fenced store and RLS run as the application role. The runtime is ``FakeRuntime``
returning a one-task plan for a read-only tool; the tool sinks and policy are in-memory. The worker
is given no tenant list: the tenant comes from ``platform.due_missions`` (mission_engine_0003).

A random tenant is used and its rows are removed in teardown. Use a disposable database.
"""

from __future__ import annotations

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
from mission_core.repositories.dispatch import DispatchClaim, DispatchRepository
from mission_core.services.fenced_tx import FencedTx
from mission_core.services.runner_ports import MissionTypeConfig, RunnerSettings
from model_gateway.interfaces import Usage
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import app_transaction, scoped_transaction
from sqlalchemy import Engine, event, text
from zogo_worker.assembler import SharedServices, SqlRunnerAssembler
from zogo_worker.dispatch_gateway import SqlDispatchGateway
from zogo_worker.poller import Poller

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
MISSION_TYPE = "reference_noop"
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"q": {"type": "string"}},
    "required": ["q"],
    "additionalProperties": False,
}


class _Adapter:
    name = "cloud_repo_read"
    version = "1"
    permissions = frozenset({"cloud.read"})

    def __init__(self) -> None:
        self.calls = 0

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.calls += 1
        return ToolResult(
            outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={"ok": True}
        )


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


@dataclass(frozen=True)
class _Rig:
    admin: Engine
    app: Engine
    tenant: UUID
    mission: UUID
    dispatch: UUID


@pytest.fixture
def rig() -> Iterator[_Rig]:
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

    tenant = new_demo_tenant(admin)
    mission, dispatch = uuid4(), uuid4()
    with admin.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (:m, :t, :a, :type, "
                "'check repo', 'queued', 'none', 'iss', 'sub', 'corr-it', :key, 'hash', "
                "now() + interval '1 day')"
            ),
            {"m": mission, "t": tenant, "a": APP, "type": MISSION_TYPE, "key": f"k-{uuid4().hex}"},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id) VALUES (:d, :m, :t, :a)"
            ),
            {"d": dispatch, "m": mission, "t": tenant, "a": APP},
        )
    try:
        yield _Rig(admin, app, tenant, mission, dispatch)
    finally:
        with admin.begin() as conn:
            for table in ("mission_event", "mission_task", "mission_dispatch", "mission"):
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = :t"),  # noqa: S608
                    {"t": tenant},
                )
        app.dispose()
        admin.dispose()


def _plan() -> AgentResult:
    return AgentResult(
        run_id=uuid4(),
        outcome="completed",
        output={
            "tasks": [
                {
                    "name": "read_repo",
                    "tool_name": "cloud_repo_read",
                    "tool_version": "1",
                    "input": {"q": "x"},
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


def test_single_claim_runs_to_verifying_and_releases_the_lease(rig: _Rig) -> None:
    adapter = _Adapter()
    registry = ToolRegistry()
    registry.register(
        ToolRegistration(
            name="cloud_repo_read",
            version="1",
            input_schema=SCHEMA,
            output_schema={"type": "object"},
            permissions=frozenset({"cloud.read"}),
            sensitivity=Sensitivity.READ,
            idempotent_safe=True,
            description="read",
        ),
        adapter,
    )
    runtime = FakeRuntime([_plan()])
    sink = _Sink()
    services = SharedServices(
        registry=registry,
        mission_types={
            MISSION_TYPE: MissionTypeConfig(
                frozenset({("cloud_repo_read", "1")}), frozenset({"cloud.read"})
            )
        },
        runner_settings=RunnerSettings(),
        housekeeping_runtime=FakeRuntime(),
        runtime_for=lambda deps: runtime,
        invocations_for=lambda engine, claim: sink,
        events_for=lambda engine, claim: sink,
        policy_for=lambda engine, claim: sink,
    )
    engines = _Engines(rig.app)
    poller = Poller(
        app_ids=[APP],
        gateway=SqlDispatchGateway(engines),  # type: ignore[arg-type]
        assembler=SqlRunnerAssembler(engines, services, "it-worker"),  # type: ignore[arg-type]
        owner="it-worker",
        poll_interval_seconds=5,
        lease_seconds=30,
    )

    stats = poller.run(once=True)

    assert stats.claimed == 1 and stats.failed == 0
    assert adapter.calls == 1
    with rig.admin.connect() as conn:
        state = conn.execute(
            text("SELECT state FROM platform.mission WHERE mission_id = :m"), {"m": rig.mission}
        ).scalar_one()
        task_status = conn.execute(
            text("SELECT status FROM platform.mission_task WHERE mission_id = :m"),
            {"m": rig.mission},
        ).scalar_one()
        lease = conn.execute(
            text(
                "SELECT lease_owner, lease_epoch FROM platform.mission_dispatch "
                "WHERE dispatch_id = :d"
            ),
            {"d": rig.dispatch},
        ).one()
        conn.rollback()
    # No verifier is configured, so the mission waits in verifying and is never reported succeeded.
    assert state == "verifying"
    assert task_status == "succeeded"
    assert lease.lease_owner is None and lease.lease_epoch == 1


def test_discovery_returns_the_tenant_to_the_app_role_without_a_tenant_setting(rig: _Rig) -> None:
    with app_transaction(rig.app, APP) as session:
        due = DispatchRepository(session).discover_due(100)
    assert (str(rig.dispatch), str(rig.mission), str(rig.tenant)) in [
        (d.dispatch_id, d.mission_id, d.tenant_id) for d in due
    ]


def test_claim_dispatch_returns_the_tenant_and_stays_scoped_to_the_app(rig: _Rig) -> None:
    with scoped_transaction(rig.app, rig.tenant, APP) as session:
        row = session.execute(
            text("SELECT tenant_id, lease_epoch FROM platform.claim_dispatch(:d, 'it-w', 30)"),
            {"d": rig.dispatch},
        ).one()
    assert row.tenant_id == rig.tenant and row.lease_epoch == 1
    with scoped_transaction(rig.app, rig.tenant, "home") as session:
        other = session.execute(
            text("SELECT count(*) FROM platform.due_missions(100)")
        ).scalar_one()
    assert other == 0  # the cloud dispatch is invisible to a home-scoped caller


def test_app_roles_can_execute_memberships_for_subject_and_public_cannot(rig: _Rig) -> None:
    signature = "platform.memberships_for_subject(text, text)"
    with rig.admin.connect() as conn:
        for role in ("zogo_app_cloud", "zogo_app_home"):
            allowed = conn.execute(
                text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                {"r": role, "f": signature},
            ).scalar_one()
            assert allowed, role
        public = conn.execute(
            text(
                "SELECT count(*) FROM pg_proc p, aclexplode(p.proacl) a "
                "WHERE p.proname = 'memberships_for_subject' AND a.grantee = 0"
            )
        ).scalar_one()
        conn.rollback()
    assert public == 0
    with scoped_transaction(rig.app, rig.tenant, APP) as session:
        found = session.execute(
            text("SELECT count(*) FROM platform.memberships_for_subject('iss', 'nobody')")
        ).scalar_one()
    assert found == 0


def test_fenced_lock_holds_off_a_reclaim_until_the_transaction_ends(rig: _Rig) -> None:
    with rig.admin.begin() as conn:
        conn.execute(
            text(
                "UPDATE platform.mission_dispatch SET lease_owner = 'holder', lease_epoch = 1, "
                "lease_expires_at = now() - interval '1 second' WHERE dispatch_id = :d"
            ),
            {"d": rig.dispatch},
        )
    holder = DispatchClaim(
        str(rig.dispatch), str(rig.mission), str(rig.tenant), APP, 1, "holder", None
    )
    claim_sql = text("SELECT count(*) FROM platform.claim_dispatch(:d, 'thief', 30)")
    with FencedTx(rig.app, rig.tenant, APP, holder).begin():
        with scoped_transaction(rig.app, rig.tenant, APP) as other:
            during = other.execute(claim_sql, {"d": rig.dispatch}).scalar_one()
        assert during == 0  # FOR SHARE is held: the reclaim finds no claimable row
    with scoped_transaction(rig.app, rig.tenant, APP) as other:
        after = other.execute(claim_sql, {"d": rig.dispatch}).scalar_one()
    assert after == 1
