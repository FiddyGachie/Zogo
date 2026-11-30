"""Z-007 duplicate-request tests against a real SQL backend (task 15.2). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role, possibly the session pooler).
Transactions run through ``scoped_transaction`` and then ``SET LOCAL ROLE zogo_app_cloud``, so RLS
and column grants apply. Nothing is set at session level and UUIDs are bound as text and cast in
SQL, so the Supabase pooler is fine. Membership inside the transaction is stubbed (whether the app
role may execute ``platform.memberships_for_subject`` is a deployment question these tests do not
answer); the API request path uses a fake auth adapter and directory.

Covered: R2.5 (one mission per Idempotency-Key, replay answers 200 with ``Idempotent-Replay``,
a different request hash answers 409), R13.7 and R13.8 (a repeated or concurrent action key makes
one provider call and one receipt), R13.11 (the call carries the key).

Rows are committed under random tenants. ``mission_event`` and ``audit_event`` are append-only by
trigger, so mission rows stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SqlActionStore, leased_action_store
from mission_core.repositories.create_tx import SqlCreateTx
from mission_core.services.action_executor import (
    ActionExecutor,
    FakeProvider,
    idempotency_key,
)
from mission_core.services.create_ports import (
    CreateActor,
    CreateCommand,
    CreateResult,
    CreateTx,
)
from mission_core.services.mission_catalog import MissionTypeSpec, StaticMissionCatalog
from mission_core.services.mission_service import MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.runner_ports import ActionResult, TaskRow
from mission_core.services.tool_invoker import InvocationScope
from mission_core.services.verification_engine import RuleSpec
from platform_core.auth import Identity
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
CREATORS = 20
EXECUTORS = 5
ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}
_MISSION_TABLES = (
    "mission",
    "mission_required_rule",
    "mission_idempotency",
    "mission_dispatch",
    "mission_event",
    "audit_event",
)
_ACTION_TABLES = (
    "action_receipt",
    "action_intent",
    "approval",
    "mission_task",
    "mission_dispatch",
    "mission",
)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True, pool_size=12
    )
    try:
        yield eng
    finally:
        eng.dispose()


# ------------------------------------------------------------------ mission creation over HTTP


class _Tx(SqlCreateTx):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


class _SqlCreator:
    """The API's creation port over the test engine, as the app role, with stubbed membership."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._service = MissionService()
        self._rules = MissionTypeRuleRegistry(
            {(APP, "scan"): [RuleSpec("r1", True, "v", "ok"), RuleSpec("r2", False, "w", "ok")]}
        )

    def create(
        self, tenant_id: UUID, app_id: str, actor: CreateActor, cmd: CreateCommand
    ) -> CreateResult:
        engine = self._engine

        @contextmanager
        def opener() -> Iterator[CreateTx]:
            with scoped_transaction(engine, tenant_id, app_id) as session:
                session.execute(text(f"SET LOCAL ROLE {ROLE}"))
                yield _Tx(session, tenant_id, app_id)

        return self._service.create(opener, actor, cmd, rule_registry=self._rules)


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def __init__(self, tenant: UUID) -> None:
        self._tenant = tenant

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        return [Membership(self._tenant, "T", Role.MEMBER)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return [APP] if tenant_id == self._tenant else []


def _build_app(engine: Engine, tenant: UUID) -> Any:
    app = create_app(load_settings(ENV), auth_adapter=_Auth(), directory=_Directory(tenant))
    app.state.mission_creator = _SqlCreator(engine)
    app.state.mission_catalog = StaticMissionCatalog(
        [MissionTypeSpec(APP, "scan", {"type": "object"})]
    )
    app.state.registry = SimpleNamespace(
        get=lambda app_id: SimpleNamespace(required_permissions=())
    )
    return app


def _post(app: Any, key: str, objective: str = "check the fleet") -> Any:
    # One client per call: each request gets its own portal, so threads do not share one.
    return TestClient(app).post(
        f"{API_PREFIX}/missions",
        json={"mission_type": "scan", "objective": objective, "inputs": {}},
        headers={
            "Authorization": "Bearer member",
            "X-Zogo-App": APP,
            "Idempotency-Key": key,
        },
    )


def _mission_counts(engine: Engine, tenant: UUID) -> dict[str, int]:
    with scoped_transaction(engine, tenant, APP) as session:
        return {
            table: int(
                session.execute(
                    text(
                        f"SELECT count(*) FROM platform.{table} "
                        "WHERE tenant_id = CAST(:t AS uuid) AND app_id = :a"
                    ),
                    {"t": str(tenant), "a": APP},
                ).scalar_one()
            )
            for table in _MISSION_TABLES
        }


def test_duplicate_create_via_api_returns_the_same_mission(engine: Engine) -> None:
    tenant = new_demo_tenant(engine)
    app = _build_app(engine, tenant)
    first = _post(app, "z007-key-sequential")
    second = _post(app, "z007-key-sequential")
    assert first.status_code == 201, first.text
    assert "Idempotent-Replay" not in first.headers
    assert second.status_code == 200, second.text
    assert second.headers["Idempotent-Replay"] == "true"
    assert second.json()["mission_id"] == first.json()["mission_id"]
    counts = _mission_counts(engine, tenant)
    assert counts["mission"] == counts["mission_dispatch"] == counts["mission_idempotency"] == 1


def test_same_key_with_a_different_request_is_a_409_and_adds_nothing(engine: Engine) -> None:
    tenant = new_demo_tenant(engine)
    app = _build_app(engine, tenant)
    assert _post(app, "z007-key-conflict").status_code == 201
    before = _mission_counts(engine, tenant)
    other = _post(app, "z007-key-conflict", objective="a different objective")
    assert other.status_code == 409, other.text
    assert other.json()["error"]["code"] == "idempotency_key_conflict"
    assert _mission_counts(engine, tenant) == before


def test_twenty_concurrent_creations_with_one_key_produce_one_mission(engine: Engine) -> None:
    tenant = new_demo_tenant(engine)
    app = _build_app(engine, tenant)
    with ThreadPoolExecutor(max_workers=CREATORS) as pool:
        responses = list(
            pool.map(lambda _: _post(app, "z007-key-race"), range(CREATORS), timeout=120)
        )
    assert all(r.status_code in (200, 201) for r in responses), [r.text for r in responses]
    assert [r.status_code for r in responses].count(201) == 1
    assert len({r.json()["mission_id"] for r in responses}) == 1
    replays = [r for r in responses if r.status_code == 200]
    assert len(replays) == CREATORS - 1
    assert all(r.headers.get("Idempotent-Replay") == "true" for r in replays)
    counts = _mission_counts(engine, tenant)
    assert counts["mission"] == counts["mission_dispatch"] == counts["mission_idempotency"] == 1
    assert counts["mission_event"] == counts["audit_event"] == 1
    assert counts["mission_required_rule"] == 2


# ------------------------------------------------------------------------ duplicate action key


@dataclass(frozen=True)
class _Claim:
    dispatch_id: str
    lease_epoch: int
    lease_owner: str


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


class _NoFence:
    def for_registration(self, registration: object) -> Any:
        return None


class _Adapter:
    name, version, permissions = "cloud_restart", "1", frozenset({"cloud.write"})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return f"service/{arguments['name']}", "restart"

    async def execute(self, context: Any, payload: dict[str, object]) -> Any:
        raise AssertionError("the provider adapter is used, not the tool adapter")


def _as_app_role(session: Session) -> None:
    session.execute(text(f"SET LOCAL ROLE {ROLE}"))


@pytest.fixture
def action_tenant(engine: Engine) -> Iterator[UUID]:
    tenant_id = new_demo_tenant(engine)
    try:
        yield tenant_id
    finally:
        with engine.begin() as conn:
            for table in _ACTION_TABLES:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                    {"t": str(tenant_id)},
                )


def _seed(engine: Engine, tenant: UUID) -> tuple[UUID, UUID, _Claim]:
    mission, dispatch, task = uuid4(), uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'restart a service', 'running', 'none', 'iss', "
                "'sub', 'corr', :key, 'hash', now() + interval '1 day')"
            ),
            {"m": str(mission), "t": str(tenant), "a": APP, "key": uuid4().hex},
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
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                "name, tool_name, tool_version, status, attempt_count, idempotent_safe, "
                "correlation_id, input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 'restart', 'cloud_restart', '1', 'running', 1, false, "
                '\'corr\', \'{"v"\\:1,"seq"\\:0,"input":{"name":"api"}}\')'
            ),
            {"i": str(task), "m": str(mission), "t": str(tenant), "a": APP},
        )
    return mission, task, _Claim(str(dispatch), 1, "w-1")


def _count(engine: Engine, table: str, tenant: UUID) -> int:
    with engine.connect() as conn:
        value = conn.execute(
            text(f"SELECT count(*) FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
            {"t": str(tenant)},
        ).scalar_one()
        conn.rollback()
    return int(value)


def _executor_factory(
    engine: Engine, tenant: UUID, claim: _Claim, provider: FakeProvider
) -> Callable[[], ActionExecutor]:
    registry = ToolRegistry()
    registry.register(
        ToolRegistration(
            name="cloud_restart",
            version="1",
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

    def build() -> ActionExecutor:
        base = leased_action_store(engine, tenant, APP, claim, session_hook=_as_app_role)
        store = _Store(base._opener, tenant, APP)  # noqa: SLF001 - reuse the fenced opener
        return ActionExecutor(
            registry, {("cloud_restart", "1"): provider}, _Policy(), store, _NoFence()
        )

    return build


def _scope(tenant: UUID, mission: UUID, task: UUID) -> InvocationScope:
    return InvocationScope(
        tenant,
        APP,
        mission,
        task,
        None,
        "zogo-system",
        "w-1",
        "system",
        "corr",
        frozenset({("cloud_restart", "1")}),
        frozenset({"cloud.write"}),
    )


def test_five_concurrent_executions_of_one_action_key_make_one_provider_call(
    engine: Engine, action_tenant: UUID
) -> None:
    mission, task, claim = _seed(engine, action_tenant)
    provider = FakeProvider()
    build = _executor_factory(engine, action_tenant, claim, provider)
    scope = _scope(action_tenant, mission, task)
    row = TaskRow(task, "restart", "running", "cloud_restart", "1", {"name": "api"})

    def run(_: int) -> ActionResult:
        return asyncio.run(build().execute(scope, row))

    with ThreadPoolExecutor(max_workers=EXECUTORS) as pool:
        results = list(pool.map(run, range(EXECUTORS), timeout=120))

    assert any(r.status == "completed" for r in results), [r.status for r in results]
    assert len(provider.calls) == 1
    assert provider.keys == [idempotency_key(mission, task)]
    assert _count(engine, "action_intent", action_tenant) == 1
    assert _count(engine, "action_receipt", action_tenant) == 1


def test_a_repeated_action_key_after_completion_does_not_call_the_provider_again(
    engine: Engine, action_tenant: UUID
) -> None:
    mission, task, claim = _seed(engine, action_tenant)
    provider = FakeProvider()
    build = _executor_factory(engine, action_tenant, claim, provider)
    scope = _scope(action_tenant, mission, task)
    row = TaskRow(task, "restart", "running", "cloud_restart", "1", {"name": "api"})
    results = [asyncio.run(build().execute(scope, row)) for _ in range(2)]
    assert [r.status for r in results] == ["completed", "completed"]
    assert len(provider.calls) == 1
    assert provider.keys == [idempotency_key(mission, task)]
    assert _count(engine, "action_intent", action_tenant) == 1
    assert _count(engine, "action_receipt", action_tenant) == 1
