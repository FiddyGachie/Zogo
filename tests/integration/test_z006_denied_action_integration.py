"""Denied-action acceptance tests for Z-006 (approval gates) and Z-005 (tool least privilege).

Task 15.3 of the mission-engine spec. The USER runs them against a migrated PostgreSQL server.

Every test drives the real ``ActionExecutor``, ``SqlActionStore``, ``ApprovalService`` and
``SqlApprovalTx`` with a counting ``FakeProvider`` and asserts that a refused action makes ZERO
provider calls and writes no ``action_intent`` row.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The store and the approval decisions run in transactions that switch with
``SET LOCAL ROLE zogo_app_cloud`` and set the tenant and app with ``set_config(..., true)``, so
RLS and column grants apply and the tests work through a transaction-mode pooler. Identifiers are
cast to text on read.

Stubbed: the policy (so a test can flip allow, require_approval and deny between approval and
execution) and membership (whether the app role may execute ``platform.memberships_for_subject``
is a deployment question that belongs to the worker wiring task).

Not covered here: the HTTP approval decision route (at the time of writing it is a stub that
always answers ``approved``) and the persisted ``PolicyService`` rules.

Rows are committed under a random tenant. ``mission_event`` and ``audit_event`` are append-only by
trigger, so those rows stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SqlActionStore, leased_action_store
from mission_core.repositories.approval_tx import SqlApprovalTx
from mission_core.services.action_executor import ActionExecutor, FakeProvider
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalService,
    DecisionResult,
)
from mission_core.services.runner_ports import ActionResult, TaskRow
from mission_core.services.tool_invoker import InvocationScope
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
REQUESTER = IdentityKey("iss", "sub")
TOOL = "cloud_restart"
PERMISSION = "cloud.write"
TTL_SECONDS = 60
_ROW_TABLES = (
    "action_receipt",
    "action_intent",
    "approval",
    "mission_task",
    "mission_dispatch",
    "mission",
)

_REQUIRE = PolicyDecision(
    decision="require_approval",
    reason_code="approval_required",
    policy_version=1,
    approval_ttl_seconds=TTL_SECONDS,
)
_ALLOW = PolicyDecision(decision="allow", reason_code="test_allow", policy_version=1)
_DENY = PolicyDecision(decision="deny", reason_code="test_deny", policy_version=2)


@dataclass(frozen=True)
class _Claim:
    dispatch_id: str
    lease_epoch: int
    lease_owner: str


class _Store(SqlActionStore):
    """Real store with a switchable membership lookup."""

    role: str | None = "member"

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.role


class _Policy:
    """Policy stub. ``decision`` can change between approval and execution."""

    def __init__(self, decision: PolicyDecision) -> None:
        self.decision = decision

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        return self.decision


class _NoFence:
    def for_registration(self, registration: object) -> Any:
        return None


class _Adapter:
    name, version, permissions = TOOL, "1", frozenset({PERMISSION})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return f"service/{arguments['name']}", "restart"

    async def execute(self, context: Any, payload: dict[str, object]) -> Any:
        raise AssertionError("the executor must call the provider, never the adapter")


def _registration() -> ToolRegistration:
    return ToolRegistration(
        name=TOOL,
        version="1",
        input_schema={
            "type": "object",
            "properties": {"name": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["name"],
        },
        output_schema={"type": "object"},
        permissions=frozenset({PERMISSION}),
        sensitivity=Sensitivity.PRODUCTION_CHANGE,
        idempotent_safe=False,
        description="Restart a service",
    )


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
    tenant_id = new_demo_tenant(engine)
    try:
        yield tenant_id
    finally:
        with engine.begin() as conn:
            for table in _ROW_TABLES:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                    {"t": str(tenant_id)},
                )


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@dataclass
class _Env:
    engine: Engine
    tenant: UUID
    mission: UUID
    task: UUID
    store: _Store
    policy: _Policy
    provider: FakeProvider
    clock: _Clock
    executor: ActionExecutor
    scope: InvocationScope

    def run(self, payload: dict[str, object] | None = None) -> ActionResult:
        row = TaskRow(self.task, "restart", "running", TOOL, "1", payload or {"name": "api"})
        return asyncio.run(self.executor.execute(self.scope, row))

    def approval_id(self) -> UUID:
        with self.engine.connect() as conn:
            value = conn.execute(
                text(
                    "SELECT CAST(approval_id AS text) FROM platform.approval "
                    "WHERE task_id = CAST(:i AS uuid) AND tenant_id = CAST(:t AS uuid) "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {"i": str(self.task), "t": str(self.tenant)},
            ).scalar_one()
            conn.rollback()
        return UUID(str(value))

    def decide(self, approver: IdentityKey, decision: str, role: str = "admin") -> DecisionResult:
        with Session(self.engine) as session:
            session.execute(
                text(
                    "SELECT set_config('zogo.tenant_id', :t, true), "
                    "set_config('zogo.app_id', :a, true)"
                ),
                {"t": str(self.tenant), "a": APP},
            )
            _as_app_role(session)
            tx = SqlApprovalTx(session, self.tenant, APP, Redactor())
            result = ApprovalService().decide(
                tx,
                ApprovalActor(approver, role, "user", "corr"),
                self.approval_id(),
                "approve" if decision == "approve" else "deny",
                "reviewed",
                datetime.now(UTC),
            )
            session.commit()
        return result

    def expire(self, at: datetime) -> int:
        with Session(self.engine) as session:
            session.execute(
                text(
                    "SELECT set_config('zogo.tenant_id', :t, true), "
                    "set_config('zogo.app_id', :a, true)"
                ),
                {"t": str(self.tenant), "a": APP},
            )
            _as_app_role(session)
            tx = SqlApprovalTx(session, self.tenant, APP, Redactor())
            sweeper = ApprovalActor(IdentityKey("zogo-system", "w1"), "system", "system", "sweep")
            count = len(ApprovalService().expire_due(tx, at, sweeper))
            session.commit()
        return count

    def scalar(self, sql: str) -> str:
        with self.engine.connect() as conn:
            value = conn.execute(
                text(sql),
                {"t": str(self.tenant), "m": str(self.mission), "i": str(self.task)},
            ).scalar_one()
            conn.rollback()
        return str(value)

    def count(self, table: str) -> int:
        return int(
            self.scalar(f"SELECT count(*) FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)")
        )

    def approval_status(self) -> str:
        return self.scalar(
            "SELECT status FROM platform.approval WHERE task_id = CAST(:i AS uuid) "
            "AND tenant_id = CAST(:t AS uuid) ORDER BY created_at DESC LIMIT 1"
        )

    def task_status(self) -> str:
        return self.scalar(
            "SELECT status FROM platform.mission_task WHERE task_id = CAST(:i AS uuid)"
        )

    def mission_state(self) -> str:
        return self.scalar("SELECT state FROM platform.mission WHERE mission_id = CAST(:m AS uuid)")

    def assert_nothing_executed(self) -> None:
        assert self.provider.calls == []
        assert self.count("action_intent") == 0
        assert self.count("action_receipt") == 0


def _env(
    engine: Engine,
    tenant: UUID,
    policy: PolicyDecision = _REQUIRE,
    *,
    allowlist: frozenset[tuple[str, str]] | None = None,
    permissions: frozenset[str] | None = None,
    register: bool = True,
) -> _Env:
    mission, dispatch, task = uuid4(), uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'restart a service', 'awaiting_approval', "
                "'approval_requested', :iss, :sub, 'corr', :key, 'hash', "
                "now() + interval '1 day')"
            ),
            {
                "m": str(mission),
                "t": str(tenant),
                "a": APP,
                "iss": REQUESTER.issuer,
                "sub": REQUESTER.subject,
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
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                "name, tool_name, tool_version, status, attempt_count, idempotent_safe, "
                "correlation_id, input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 'restart', :tool, '1', 'awaiting_approval', 1, false, "
                '\'corr\', \'{"v"\\:1,"seq"\\:0,"input":{"name":"api"}}\')'
            ),
            {"i": str(task), "m": str(mission), "t": str(tenant), "a": APP, "tool": TOOL},
        )
    claim = _Claim(str(dispatch), 1, "w-1")
    base = leased_action_store(engine, tenant, APP, claim, session_hook=_as_app_role)
    store = _Store(base._opener, tenant, APP)  # noqa: SLF001 - reuse the fenced opener
    registry = ToolRegistry()
    if register:
        registry.register(_registration(), _Adapter())
    provider = FakeProvider()
    policy_stub = _Policy(policy)
    clock = _Clock()
    executor = ActionExecutor(
        registry,
        {(TOOL, "1"): provider},
        policy_stub,
        store,
        _NoFence(),
        clock=clock,
    )
    scope = InvocationScope(
        tenant,
        APP,
        mission,
        task,
        None,
        REQUESTER.issuer,
        REQUESTER.subject,
        "member",
        "corr",
        frozenset({(TOOL, "1")}) if allowlist is None else allowlist,
        frozenset({PERMISSION}) if permissions is None else permissions,
    )
    return _Env(engine, tenant, mission, task, store, policy_stub, provider, clock, executor, scope)


def _request_approval(env: _Env) -> None:
    """First execution: no approval exists, so one is requested and nothing runs."""

    result = env.run()
    assert result.status == "awaiting_approval"
    assert env.approval_status() == "pending"
    env.assert_nothing_executed()


# ------------------------------------------------------------------ Z-006: approval gate


def test_unapproved_write_is_blocked_with_zero_provider_calls(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    # Repeated attempts while pending stay blocked.
    assert env.run().status == "awaiting_approval"
    env.assert_nothing_executed()


def test_denied_approval_cannot_execute_and_fails_the_task(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "bob"), "deny").code == "ok"
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "approval_not_authorising")
    assert env.approval_status() == "denied"
    assert env.task_status() == "failed"
    assert env.mission_state() == "failed"
    env.assert_nothing_executed()


def test_expired_approval_cannot_execute(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.expire(env.clock.now + timedelta(seconds=TTL_SECONDS + 1)) == 1
    assert env.approval_status() == "expired"
    assert env.task_status() == "failed"
    assert env.mission_state() == "failed"
    env.clock.now += timedelta(seconds=TTL_SECONDS + 1)
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "approval_not_authorising")
    env.assert_nothing_executed()


def test_approved_but_past_its_ttl_cannot_execute(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "bob"), "approve").code == "ok"
    assert env.approval_status() == "approved"
    env.clock.now += timedelta(seconds=TTL_SECONDS + 1)
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "approval_not_authorising")
    assert env.approval_status() == "approved"  # not consumed
    env.assert_nothing_executed()


def test_self_approval_by_the_requesting_identity_is_refused(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(REQUESTER, "approve").code == "self_approval_forbidden"
    assert env.approval_status() == "pending"
    assert env.run().status == "awaiting_approval"
    env.assert_nothing_executed()


def test_same_subject_from_another_issuer_is_a_different_identity(
    engine: Engine, tenant: UUID
) -> None:
    """Positive control: a valid approval executes exactly once and is then consumed."""

    env = _env(engine, tenant)
    _request_approval(env)
    other = IdentityKey("other-iss", REQUESTER.subject)
    assert env.decide(other, "approve").code == "ok"
    assert env.run().status == "completed"
    assert len(env.provider.calls) == 1
    assert env.approval_status() == "consumed"
    # A second run returns the stored result and does not call the provider again.
    assert env.run().status == "completed"
    assert len(env.provider.calls) == 1


def test_changed_parameter_after_approval_is_refused(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "bob"), "approve").code == "ok"
    result = env.run({"name": "api", "reason": "changed after approval"})
    assert (result.status, result.error_code) == ("failed", "action_hash_mismatch")
    assert env.approval_status() == "approved"  # not consumed
    env.assert_nothing_executed()


def test_approver_without_an_approver_role_is_refused(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "carol"), "approve", role="viewer").code == "forbidden"
    assert env.approval_status() == "pending"
    assert env.run().status == "awaiting_approval"
    env.assert_nothing_executed()


# ------------------------------------------------------------------ Z-006: revalidation


def test_membership_removed_between_approval_and_execution_blocks_it(
    engine: Engine, tenant: UUID
) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "bob"), "approve").code == "ok"
    env.store.role = None  # membership revoked after the approval
    result = env.run()
    assert (result.status, result.error_code) == ("policy_denied", "actor_not_authorised")
    assert env.approval_status() == "approved"  # not consumed
    env.assert_nothing_executed()


def test_policy_that_now_denies_blocks_an_approved_action(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant)
    _request_approval(env)
    assert env.decide(IdentityKey("iss", "bob"), "approve").code == "ok"
    env.policy.decision = _DENY  # policy changed after the approval
    result = env.run()
    assert (result.status, result.error_code) == ("policy_denied", "policy_denied_at_execution")
    assert env.approval_status() == "approved"  # not consumed
    env.assert_nothing_executed()


def test_default_deny_policy_blocks_a_write_without_requesting_approval(
    engine: Engine, tenant: UUID
) -> None:
    env = _env(engine, tenant, policy=_DENY)
    result = env.run()
    assert (result.status, result.error_code) == ("policy_denied", "policy_denied_at_execution")
    assert env.count("approval") == 0
    env.assert_nothing_executed()


# ------------------------------------------------------------------ Z-005: least privilege


def test_tool_outside_the_allowlist_is_denied(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant, policy=_ALLOW, allowlist=frozenset({("cloud_read", "1")}))
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "tool_not_permitted")
    assert env.count("approval") == 0
    env.assert_nothing_executed()


def test_missing_granted_permission_is_denied(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant, policy=_ALLOW, permissions=frozenset({"cloud.read"}))
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "tool_not_permitted")
    env.assert_nothing_executed()


def test_unregistered_tool_is_denied(engine: Engine, tenant: UUID) -> None:
    env = _env(engine, tenant, policy=_ALLOW, register=False)
    result = env.run()
    assert (result.status, result.error_code) == ("failed", "tool_not_permitted")
    env.assert_nothing_executed()
