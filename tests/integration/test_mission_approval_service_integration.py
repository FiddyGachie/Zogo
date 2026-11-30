"""Database tests for ApprovalService with SqlApprovalTx (task 7.6). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Each test runs in one
transaction, switches with ``SET LOCAL ROLE zogo_app_cloud``, sets the tenant and app with
``set_config(..., true)`` and rolls back, so it works through the session pooler and leaves no
rows. The migrated database comes from the integration conftest.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from mission_core.domain.action_hash import ActionHashInput
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import PolicyDecision
from mission_core.repositories.approval_tx import SqlApprovalTx
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRefusedError,
    ApprovalService,
    MissionRef,
)
from platform_core.db.engine import normalize_database_url
from platform_core.seed import constants
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
TENANT = constants.TENANT_ALPHA_ID
OTHER_TENANT = constants.TENANT_BETA_ID
APP = "cloud"
REQUESTER = IdentityKey("iss", "alice")
APPROVER = IdentityKey("iss", "bob")
NOW = datetime.now(UTC)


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


@contextmanager
def _scoped(engine: Engine, tenant: UUID) -> Iterator[Connection]:
    conn = engine.connect()
    trans = conn.begin()
    try:
        conn.execute(
            text(
                "SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"
            ),
            {"t": str(tenant), "a": APP},
        )
        conn.exec_driver_sql("SET LOCAL ROLE zogo_app_cloud")
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _seed(conn: Connection) -> tuple[UUID, UUID]:
    mission, task = uuid4(), uuid4()
    conn.execute(
        text(
            "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
            "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
            "request_hash, deadline_at) VALUES (:m, :t, :a, 'reference_noop', 'o', 'running', "
            "'none', 'iss', 'alice', 'corr', :k, 'h', now() + interval '1 day')"
        ),
        {"m": mission, "t": TENANT, "a": APP, "k": uuid4().hex},
    )
    conn.execute(
        text(
            "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, name, "
            "tool_name, tool_version, status, correlation_id) "
            "VALUES (:i, :m, :t, :a, 'n', 'cloud_issue_create', '1', 'running', 'corr')"
        ),
        {"i": task, "m": mission, "t": TENANT, "a": APP},
    )
    return mission, task


def _ctx(mission: UUID, task: UUID) -> tuple[MissionRef, ActionHashInput, PolicyDecision]:
    ref = MissionRef(mission, TENANT, APP, REQUESTER, "corr")
    ah = ActionHashInput(
        str(TENANT), APP, str(mission), "cloud_issue_create", "1", "repo/x", "create",
        {"title": "t"}, f"{mission}:{task}:0",
    )  # fmt: skip
    decision = PolicyDecision(
        decision="require_approval",
        reason_code="approval_required",
        policy_version=1,
        approval_ttl_seconds=60,
    )
    return ref, ah, decision


def _state(conn: Connection, mission: UUID) -> str:
    return str(
        conn.execute(
            text("SELECT state FROM platform.mission WHERE mission_id = :m"), {"m": mission}
        ).scalar_one()
    )


def _actor(identity: IdentityKey, role: str = "admin") -> ApprovalActor:
    return ApprovalActor(identity, role, "user", "corr")


def test_request_approve_consume_round_trip_and_audit(engine: Engine) -> None:
    with _scoped(engine, TENANT) as conn:
        mission, task = _seed(conn)
        tx = SqlApprovalTx(Session(bind=conn), TENANT, APP, Redactor())
        svc = ApprovalService()
        ref, ah, decision = _ctx(mission, task)
        rec = svc.request(
            tx, ref, task, decision, ah, "Create issue", NOW, _actor(REQUESTER, "member")
        )
        assert _state(conn, mission) == "awaiting_approval"
        assert svc.decide(tx, _actor(REQUESTER), rec.approval_id, "approve", "me", NOW).code == (
            "self_approval_forbidden"
        )
        assert svc.decide(tx, _actor(APPROVER), rec.approval_id, "approve", "ok", NOW).code == "ok"
        assert _state(conn, mission) == "running"
        svc.consume(tx, rec.approval_id, rec.action_hash, NOW, _actor(APPROVER))
        with pytest.raises(ApprovalRefusedError):
            svc.consume(tx, rec.approval_id, rec.action_hash, NOW, _actor(APPROVER))
        actions = conn.execute(
            text("SELECT action FROM platform.audit_event WHERE mission_id = :m"), {"m": mission}
        ).scalars()
        assert {"approval_requested", "approval_decided", "approval_consumed"} <= set(actions)


def test_expire_due_fails_task_and_mission(engine: Engine) -> None:
    with _scoped(engine, TENANT) as conn:
        mission, task = _seed(conn)
        tx = SqlApprovalTx(Session(bind=conn), TENANT, APP, Redactor())
        svc = ApprovalService()
        ref, ah, decision = _ctx(mission, task)
        rec = svc.request(tx, ref, task, decision, ah, "d", NOW, _actor(REQUESTER))
        sweeper = ApprovalActor(IdentityKey("zogo-system", "w1"), "system", "system", "sweep")
        assert len(svc.expire_due(tx, NOW + timedelta(seconds=61), sweeper)) == 1
        assert _state(conn, mission) == "failed"
        status = conn.execute(
            text("SELECT status FROM platform.mission_task WHERE task_id = :i"), {"i": task}
        ).scalar_one()
        assert status == "failed"
        assert tx.get_approval(rec.approval_id) is not None


def test_other_tenant_cannot_see_the_approval(engine: Engine) -> None:
    with _scoped(engine, TENANT) as conn:
        mission, task = _seed(conn)
        tx = SqlApprovalTx(Session(bind=conn), TENANT, APP, Redactor())
        ref, ah, decision = _ctx(mission, task)
        rec = ApprovalService().request(tx, ref, task, decision, ah, "d", NOW, _actor(REQUESTER))
        other = SqlApprovalTx(Session(bind=conn), OTHER_TENANT, APP, Redactor())
        assert other.get_approval(rec.approval_id) is None
