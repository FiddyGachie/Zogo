"""Database tests for ``MissionService.cancel`` and ``SqlCancelTx`` (task 8.7). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The service's own transactions run through ``scoped_transaction`` and then
``SET LOCAL ROLE zogo_app_cloud``, so RLS and the column grants apply. Membership is stubbed,
because whether the app role may execute ``platform.memberships_for_subject`` is a deployment
question these tests do not answer.

Rows are committed under a random tenant. ``mission_event`` and ``audit_event`` are append-only by
trigger, so those rows stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.repositories.reconcile_tx import SqlCancelTx
from mission_core.services.cancel_ports import CancelActor, CancelCommand, CancelError, CancelTx
from mission_core.services.mission_service import MissionService
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text

from tests.integration_support import create_test_engine, ensure_demo_tenants

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
OWNER = IdentityKey("iss", "sub")  # the actor the seed writes on the mission
_ROW_TABLES = ("action_intent", "approval", "mission_task", "mission")


class _Tx(SqlCancelTx):
    role: str | None = "member"

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.role


def _opener(
    engine: Engine, tenant: UUID, role: str | None = "member"
) -> Callable[[], AbstractContextManager[CancelTx]]:
    @contextmanager
    def opener() -> Iterator[CancelTx]:
        with scoped_transaction(engine, tenant, APP) as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            tx = _Tx(session, tenant, APP)
            tx.role = role
            yield tx

    return opener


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


def _seed(engine: Engine, tenant: UUID, *, state: str = "running", in_flight: bool = False) -> UUID:
    mission, task = uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'restart a service', :s, 'none', 'iss', "
                "'sub', 'corr', :key, 'hash', now() + interval '1 day')"
            ),
            {"m": str(mission), "t": str(tenant), "a": APP, "s": state, "key": uuid4().hex},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                "name, tool_name, tool_version, status, attempt_count, idempotent_safe, "
                "correlation_id, input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 'restart', 'cloud_restart', '1', 'pending', 0, "
                'false, \'corr\', \'{"v"\\:1,"seq"\\:0,"input":{"name":"api"}}\')'
            ),
            {"i": str(task), "m": str(mission), "t": str(tenant), "a": APP},
        )
        if in_flight:
            conn.execute(
                text(
                    "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, "
                    "mission_id, task_id, idempotency_key, action_hash, target, operation, "
                    "status, expected_state) VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :a, "
                    "CAST(:m AS uuid), CAST(:k AS uuid), :key, :h, 'service/api', 'restart', "
                    "'intended', CAST('{}' AS json))"
                ),
                {
                    "i": str(uuid4()),
                    "t": str(tenant),
                    "a": APP,
                    "m": str(mission),
                    "k": str(task),
                    "key": f"{mission}:{task}:0",
                    "h": "a" * 64,
                },
            )
    return mission


def _row(engine: Engine, sql: str, **params: object) -> tuple[object, ...]:
    with engine.connect() as conn:
        row = conn.execute(text(sql), params).one()
        conn.rollback()
    return tuple(row)


def _state(engine: Engine, mission: UUID) -> tuple[object, ...]:
    return _row(
        engine,
        "SELECT state, state_reason, cancel_requested_at IS NOT NULL FROM platform.mission "
        "WHERE mission_id = CAST(:m AS uuid)",
        m=str(mission),
    )


def _cancel(
    engine: Engine,
    tenant: UUID,
    mission: UUID,
    role: str | None = "member",
    who: IdentityKey = OWNER,
) -> object:
    return MissionService().cancel(
        _opener(engine, tenant, role),
        CancelActor(who, "corr-c"),
        mission,
        CancelCommand("not needed"),
    )


def test_no_in_flight_action_cancels_with_m13_and_cancels_open_tasks(
    engine: Engine, tenant: UUID
) -> None:
    mission = _seed(engine, tenant)
    result = _cancel(engine, tenant, mission)
    assert getattr(result, "completed") is True  # noqa: B009
    assert _state(engine, mission) == ("cancelled", "cancelled_by_user", True)
    status = _row(
        engine,
        "SELECT status FROM platform.mission_task WHERE mission_id = CAST(:m AS uuid)",
        m=str(mission),
    )
    assert status == ("cancelled",)
    events = _row(
        engine,
        "SELECT count(*) FROM platform.mission_event WHERE mission_id = CAST(:m AS uuid) "
        "AND event_type IN ('cancel_requested', 'state_transition')",
        m=str(mission),
    )
    assert events == (2,)


def test_in_flight_action_gives_202_and_keeps_the_state(engine: Engine, tenant: UUID) -> None:
    mission = _seed(engine, tenant, in_flight=True)
    result = _cancel(engine, tenant, mission)
    assert getattr(result, "completed") is False  # noqa: B009
    assert _state(engine, mission) == ("running", "none", True)
    first = _row(
        engine,
        "SELECT cancel_requested_at FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        m=str(mission),
    )
    _cancel(engine, tenant, mission)  # repeat: 202, timestamp unchanged
    again = _row(
        engine,
        "SELECT cancel_requested_at FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
        m=str(mission),
    )
    assert first == again


@pytest.mark.parametrize(
    ("state", "code"),
    [
        ("succeeded", "mission_terminal"),
        ("needs_attention", "reconciliation_required"),
    ],
)
def test_terminal_and_needs_attention_are_409(
    engine: Engine, tenant: UUID, state: str, code: str
) -> None:
    mission = _seed(engine, tenant, state=state)
    with pytest.raises(CancelError) as err:
        _cancel(engine, tenant, mission)
    assert err.value.code == code
    assert _state(engine, mission)[2] is False


def test_other_member_and_viewer_are_403_and_unknown_or_other_tenant_is_404(
    engine: Engine, tenant: UUID
) -> None:
    mission = _seed(engine, tenant)
    with pytest.raises(CancelError) as stranger:
        _cancel(engine, tenant, mission, who=IdentityKey("iss", "someone-else"))
    assert stranger.value.code == "forbidden"
    with pytest.raises(CancelError) as viewer:
        _cancel(engine, tenant, mission, role="viewer")
    assert viewer.value.code == "forbidden"
    with pytest.raises(CancelError) as other_tenant:
        _cancel(engine, uuid4(), mission, role="owner")
    assert other_tenant.value.code == "not_found"
    assert _state(engine, mission) == ("running", "none", False)
