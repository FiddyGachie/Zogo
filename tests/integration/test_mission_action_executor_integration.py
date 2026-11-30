"""Database tests for ``SqlActionStore`` and ``ActionExecutor`` (task 8.1). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The store's own transactions go through ``FencedTx`` and switch to ``zogo_app_cloud``
with ``SET LOCAL ROLE`` so RLS and column grants apply. Membership is stubbed, because whether the
app role may execute ``platform.memberships_for_subject`` is a deployment question these tests do
not answer; a membership integration test belongs to the worker wiring task.

Rows are committed under a random tenant. ``mission_event`` and ``audit_event`` are append-only by
trigger, so those rows stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SqlActionStore, leased_action_store
from mission_core.services.action_executor import (
    ActionExecutor,
    FakeProvider,
    NewIntent,
    idempotency_key,
)
from mission_core.services.approval_service import ApprovalRefusedError
from mission_core.services.runner_ports import TaskRow
from mission_core.services.tool_invoker import InvocationScope
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine, ensure_demo_tenants

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
_ROW_TABLES = (
    "action_receipt",
    "action_intent",
    "approval",
    "mission_task",
    "mission_dispatch",
    "mission",
)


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


def _as_app_role(session: Session) -> None:
    session.execute(text(f"SET LOCAL ROLE {ROLE}"))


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
    tenant_id = uuid4()
    ensure_demo_tenants(engine, tenant_id)
    try:
        yield tenant_id
    finally:
        with engine.begin() as conn:
            for table in _ROW_TABLES:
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


def _store(engine: Engine, tenant: UUID, claim: _Claim) -> _Store:
    base = leased_action_store(engine, tenant, APP, claim, session_hook=_as_app_role)
    return _Store(base._opener, tenant, APP)  # noqa: SLF001 - reuse the fenced opener


def _count(engine: Engine, table: str, tenant: UUID) -> int:
    with engine.connect() as conn:
        value = conn.execute(
            text(f"SELECT count(*) FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
            {"t": str(tenant)},
        ).scalar_one()
        conn.rollback()
    return int(value)


def _intent(mission: UUID, task: UUID) -> NewIntent:
    return NewIntent(
        uuid4(),
        mission,
        task,
        idempotency_key(mission, task),
        "h" * 64,
        "service/api",
        "restart",
        None,
        {"applied": True, "operation": "restart"},
    )


def test_duplicate_intent_key_inserts_once(engine: Engine, tenant: UUID) -> None:
    mission, task, claim = _seed(engine, tenant)
    store = _store(engine, tenant, claim)
    now = datetime.now(UTC)
    first = store.commit_intent(_intent(mission, task), None, now, "corr")
    second = store.commit_intent(_intent(mission, task), None, now, "corr")
    assert first.created is True and second.created is False
    assert second.intent.intent_id == first.intent.intent_id
    assert _count(engine, "action_intent", tenant) == 1


def test_refused_approval_rolls_back_the_intent(engine: Engine, tenant: UUID) -> None:
    mission, task, claim = _seed(engine, tenant)
    store = _store(engine, tenant, claim)
    bad = NewIntent(**{**_intent(mission, task).__dict__, "approval_id": uuid4()})
    with pytest.raises(ApprovalRefusedError):
        store.commit_intent(bad, "h" * 64, datetime.now(UTC), "corr")
    assert _count(engine, "action_intent", tenant) == 0


def test_executor_applies_once_and_confirms(engine: Engine, tenant: UUID) -> None:
    mission, task, claim = _seed(engine, tenant)
    registry = ToolRegistry()
    registration = ToolRegistration(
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
    )

    class _Adapter:
        name, version, permissions = "cloud_restart", "1", frozenset({"cloud.write"})

        def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
            return f"service/{arguments['name']}", "restart"

        async def execute(self, context: Any, payload: dict[str, object]) -> Any:
            raise AssertionError

    registry.register(registration, _Adapter())
    provider = FakeProvider()
    executor = ActionExecutor(
        registry,
        {("cloud_restart", "1"): provider},
        _Policy(),
        _store(engine, tenant, claim),
        _NoFence(),
    )
    scope = InvocationScope(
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
    row = TaskRow(task, "restart", "running", "cloud_restart", "1", {"name": "api"})
    results = [asyncio.run(executor.execute(scope, row)) for _ in range(2)]
    assert [r.status for r in results] == ["completed", "completed"]
    assert len(provider.calls) == 1
    assert _count(engine, "action_receipt", tenant) == 1
    with engine.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM platform.action_intent WHERE tenant_id = CAST(:t AS uuid)"),
            {"t": str(tenant)},
        ).scalar_one()
        conn.rollback()
    assert status == "confirmed_applied"
