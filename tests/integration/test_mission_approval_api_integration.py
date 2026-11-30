"""HTTP decision path against SQL: POST /approvals/{id}/decision (task 12.3). The USER runs it.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The decider's transactions run through ``scoped_transaction`` and then
``SET LOCAL ROLE zogo_app_cloud``, so RLS and the column grants apply. Auth and directory are
fakes, because identity providers are not under test. Rows are committed under a random tenant;
``mission_event`` and ``audit_event`` are append-only, so those rows stay. Use a disposable DB.
"""

# ruff: noqa: S608
from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.repositories.approval_tx import SqlApprovalDecider
from platform_core.auth import Identity
from platform_core.db.engine import normalize_database_url
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

from tests.integration_support import create_test_engine, ensure_demo_tenants

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}
BODY = {"decision": "approve", "rationale": "reviewed"}
_TABLES = ("approval", "mission_task", "mission_dispatch", "mission")


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="iss")


class _Directory:
    def __init__(self, tenants: dict[str, tuple[UUID, Role]]) -> None:
        self._tenants = tenants

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        found = self._tenants.get(subject)
        return [] if found is None else [Membership(found[0], "T", found[1])]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return [APP]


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
def tenants(engine: Engine) -> Iterator[tuple[UUID, UUID]]:
    mine, theirs = uuid4(), uuid4()
    ensure_demo_tenants(engine, mine, theirs)
    try:
        yield mine, theirs
    finally:
        with engine.begin() as conn:
            for tenant in (mine, theirs):
                for table in _TABLES:
                    conn.execute(
                        text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                        {"t": str(tenant)},
                    )


def _client(engine: Engine, tenants: tuple[UUID, UUID], now: datetime) -> TestClient:
    mine, theirs = tenants
    directory = _Directory(
        {
            "requester": (mine, Role.ADMIN),
            "approver": (mine, Role.ADMIN),
            "member": (mine, Role.MEMBER),
            "stranger": (theirs, Role.ADMIN),
        }
    )
    app = create_app(load_settings(ENV), auth_adapter=_Auth(), directory=directory)

    def hook(session: Session) -> None:
        session.execute(text(f"SET LOCAL ROLE {ROLE}"))

    app.state.approval_decider = SqlApprovalDecider(engine, clock=lambda: now, session_hook=hook)
    return TestClient(app)


def _seed(engine: Engine, tenant: UUID, *, expires_in: int = 300) -> tuple[UUID, UUID]:
    mission, task, approval = uuid4(), uuid4(), uuid4()
    summary = '{"description":"Create issue","allow_self_approval":false}'
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'o', 'awaiting_approval', 'approval_requested', "
                "'iss', 'requester', 'corr', :k, 'h', now() + interval '1 day')"
            ),
            {"m": str(mission), "t": str(tenant), "a": APP, "k": uuid4().hex},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                "name, tool_name, tool_version, status, correlation_id) VALUES "
                "(CAST(:i AS uuid), CAST(:m AS uuid), CAST(:t AS uuid), :a, 'n', "
                "'cloud_issue_create', '1', 'awaiting_approval', 'corr')"
            ),
            {"i": str(task), "m": str(mission), "t": str(tenant), "a": APP},
        )
        conn.execute(
            text(
                "INSERT INTO platform.approval (approval_id, tenant_id, app_id, mission_id, "
                "task_id, action_hash, action_summary, requester_issuer, requester_subject, "
                "status, created_at, expires_at) VALUES (CAST(:ap AS uuid), CAST(:t AS uuid), "
                ":a, CAST(:m AS uuid), CAST(:i AS uuid), :h, CAST(:s AS json), 'iss', "
                "'requester', 'pending', now(), now() + make_interval(secs => :ttl))"
            ),
            {
                "ap": str(approval),
                "t": str(tenant),
                "a": APP,
                "m": str(mission),
                "i": str(task),
                "h": "a" * 64,
                "s": summary,
                "ttl": expires_in,
            },
        )
    return approval, mission


def _post(client: TestClient, subject: str, approval: UUID) -> Any:
    return client.post(
        f"{API_PREFIX}/approvals/{approval}/decision",
        json=BODY,
        headers={"Authorization": f"Bearer {subject}", "X-Zogo-App": APP},
    )


def _row(engine: Engine, sql: str, params: dict[str, object]) -> Any:
    with engine.begin() as conn:
        return conn.execute(text(sql), params).first()


def test_approve_over_http_persists_status_mission_state_and_audit(
    engine: Engine, tenants: tuple[UUID, UUID]
) -> None:
    approval, mission = _seed(engine, tenants[0])
    client = _client(engine, tenants, datetime.now(UTC))
    response = _post(client, "approver", approval)
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["action_summary"]["description"] == "Create issue"
    row = _row(
        engine,
        "SELECT status, approver_subject FROM platform.approval "
        "WHERE approval_id = CAST(:a AS uuid)",
        {"a": str(approval)},
    )
    assert tuple(row) == ("approved", "approver")
    state = _row(
        engine,
        "SELECT state FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        {"m": str(mission)},
    )
    assert state[0] == "running"
    audit = _row(
        engine,
        "SELECT count(*) FROM platform.audit_event WHERE mission_id = CAST(:m AS uuid) "
        "AND action = 'approval_decided'",
        {"m": str(mission)},
    )
    assert audit[0] == 1


def test_self_member_stranger_and_replay_are_refused_without_changing_state(
    engine: Engine, tenants: tuple[UUID, UUID]
) -> None:
    approval, _ = _seed(engine, tenants[0])
    client = _client(engine, tenants, datetime.now(UTC))
    assert _post(client, "requester", approval).json()["error"]["code"] == (
        "self_approval_forbidden"
    )
    assert _post(client, "member", approval).status_code == 403
    assert _post(client, "stranger", approval).status_code == 404
    status = _row(
        engine,
        "SELECT status FROM platform.approval WHERE approval_id = CAST(:a AS uuid)",
        {"a": str(approval)},
    )
    assert status[0] == "pending"
    assert _post(client, "approver", approval).status_code == 200
    again = _post(client, "approver", approval)
    assert again.status_code == 409 and again.json()["error"]["code"] == "approval_not_pending"


def test_decision_after_expiry_is_409_and_expiry_is_committed(
    engine: Engine, tenants: tuple[UUID, UUID]
) -> None:
    approval, mission = _seed(engine, tenants[0], expires_in=60)
    client = _client(engine, tenants, datetime.now(UTC) + timedelta(seconds=120))
    response = _post(client, "approver", approval)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "approval_expired"
    status = _row(
        engine,
        "SELECT status FROM platform.approval WHERE approval_id = CAST(:a AS uuid)",
        {"a": str(approval)},
    )
    assert status[0] == "expired"
    state = _row(
        engine,
        "SELECT state, state_reason FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        {"m": str(mission)},
    )
    assert tuple(state) == ("failed", "approval_expired")
