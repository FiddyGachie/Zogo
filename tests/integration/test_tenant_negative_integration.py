"""Cross-tenant negative tests, one per ``tenant_id`` table (R6.5). Registered in
tests/tenant_registry.py.

Each test creates a row in Tenant A, then acts as a member of Tenant B only (Request_Context for
B, ``SET LOCAL ROLE zogo_platform`` so RLS applies): read returns nothing, update returns nothing,
delete returns False, list holds zero Tenant A rows, and the Tenant A row is unchanged. The
repository returns ``None``/``False`` for a missing and a cross-tenant row alike, which routes map
to the same 404 ``not_found`` (R6.3). Audit rows are append-only, so update and delete raise
``AppendOnlyError`` and the audit test leaves one small history row in tenant alpha.

Run against a MIGRATED and SEEDED database with ``ZOGO_TEST_ADMIN_DATABASE_URL`` set.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.permissions import Role
from platform_core.repositories import (
    AppendOnlyError,
    AppInstallationRecord,
    AppInstallationRepository,
    AuditEventRecord,
    AuditRepository,
    MembershipRecord,
    MembershipRepository,
)
from platform_core.request_context import RequestContext
from platform_core.seed import constants
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ALPHA, BETA = constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID
_SET_TENANT = text("SELECT set_config('zogo.tenant_id', :tenant_id, true)")


def _ctx(tenant_id: UUID, subject: str) -> RequestContext:
    return RequestContext(
        subject=subject,
        issuer=constants.LOCAL_ISSUER,
        tenant_id=tenant_id,
        tenant_name="Tenant",
        app_id=None,
        role=Role.OWNER,
        correlation_id=f"corr-{uuid4().hex}",
    )


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    variable = "ZOGO_TEST_ADMIN_DATABASE_URL"
    url = os.environ.get(variable, "").strip()
    if not url:
        pytest.fail(f"{variable} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=variable), hide_parameters=True)
    try:
        yield eng
    finally:
        eng.dispose()


def _session(engine: Engine, ctx: RequestContext) -> Session:
    """One transaction: tenant setting first, then ``SET LOCAL ROLE`` so RLS applies."""
    session = Session(engine)
    session.begin()
    session.execute(_SET_TENANT, {"tenant_id": str(ctx.tenant_id)})
    session.execute(text("SET LOCAL ROLE zogo_platform"))
    return session


def _cleanup(engine: Engine, table: str, row_id: UUID) -> None:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE zogo_platform"))
        conn.execute(_SET_TENANT, {"tenant_id": str(ALPHA)})
        conn.execute(text(f"DELETE FROM {table} WHERE id = :i"), {"i": row_id})  # noqa: S608
        conn.execute(text("RESET ROLE"))


def test_membership_cross_tenant_negative(engine: Engine) -> None:
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    entity = MembershipRecord(
        id=uuid4(),
        tenant_id=ALPHA,
        subject=f"it-{uuid4().hex}",
        issuer=constants.LOCAL_ISSUER,
        role=Role.VIEWER,
    )
    with _session(engine, ctx_a) as session:
        row = MembershipRepository(ctx_a, session).add(entity)
        session.commit()
    try:
        with _session(engine, ctx_b) as session:
            repo = MembershipRepository(ctx_b, session)
            assert repo.get(row.id) is None
            assert repo.update(row.id, {"role": Role.OWNER}) is None
            assert repo.delete(row.id) is False
            assert all(m.id != row.id and m.tenant_id == BETA for m in repo.list(limit=200))
            session.rollback()
        with _session(engine, ctx_a) as session:
            assert MembershipRepository(ctx_a, session).get(row.id) == row
            session.rollback()
    finally:
        _cleanup(engine, "platform.membership", row.id)


def test_app_installation_cross_tenant_negative(engine: Engine) -> None:
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    entity = AppInstallationRecord(id=uuid4(), tenant_id=ALPHA, app_id=f"it_{uuid4().hex[:20]}")
    with _session(engine, ctx_a) as session:
        row = AppInstallationRepository(ctx_a, session).add(entity)
        session.commit()
    try:
        with _session(engine, ctx_b) as session:
            repo = AppInstallationRepository(ctx_b, session)
            assert repo.get(row.id) is None
            assert repo.update(row.id, {"app_id": f"it_{uuid4().hex[:20]}"}) is None
            assert repo.delete(row.id) is False
            assert all(i.id != row.id and i.tenant_id == BETA for i in repo.list(limit=200))
            session.rollback()
        with _session(engine, ctx_a) as session:
            assert AppInstallationRepository(ctx_a, session).get(row.id) == row
            session.rollback()
    finally:
        _cleanup(engine, "platform.app_installation", row.id)


def test_audit_event_cross_tenant_negative(engine: Engine) -> None:
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    entity = AuditEventRecord(
        id=uuid4(),
        tenant_id=ALPHA,
        actor_subject="alice",
        action="it.negative.audit",
        target_id="t",
        correlation_id=ctx_a.correlation_id,
        occurred_at=datetime.now(UTC),
    )
    with _session(engine, ctx_a) as session:
        row = AuditRepository(ctx_a, session).add(entity)
        session.commit()
    with _session(engine, ctx_b) as session:
        repo = AuditRepository(ctx_b, session)
        assert repo.get(row.id) is None
        with pytest.raises(AppendOnlyError):
            repo.update(row.id, {"action": "it.changed"})
        with pytest.raises(AppendOnlyError):
            repo.delete(row.id)
        assert all(e.id != row.id and e.tenant_id == BETA for e in repo.list(limit=200))
        session.rollback()
    with _session(engine, ctx_a) as session:
        assert AuditRepository(ctx_a, session).get(row.id) == row
        session.rollback()


def test_agent_run_cross_tenant_negative(engine: Engine) -> None:
    ctx_b = _ctx(BETA, "bob")
    with _session(engine, ctx_b) as session:
        session.execute(text("SELECT set_config('zogo.app_id', 'cloud', true)"))
        rows = session.execute(
            text("SELECT agent_run_id FROM platform.agent_run WHERE tenant_id = :tenant_id"),
            {"tenant_id": str(ALPHA)},
        ).all()
        assert rows == []
        session.rollback()


def test_tool_invocation_cross_tenant_negative(engine: Engine) -> None:
    ctx_b = _ctx(BETA, "bob")
    with _session(engine, ctx_b) as session:
        session.execute(text("SELECT set_config('zogo.app_id', 'cloud', true)"))
        rows = session.execute(
            text("SELECT invocation_id FROM platform.tool_invocation WHERE tenant_id = :tenant_id"),
            {"tenant_id": str(ALPHA)},
        ).all()
        assert rows == []
        session.rollback()


def test_home_entities_cross_tenant_negative() -> None:
    """Every Home table must enforce forced tenant/app RLS for the application role."""
    variable = "ZOGO_TEST_ADMIN_DATABASE_URL"
    url = os.environ.get(variable, "").strip()
    if not url:
        pytest.fail(f"{variable} is not set; these integration tests require it", pytrace=False)
    home_engine = create_test_engine(
        normalize_database_url(url, variable=variable),
        hide_parameters=True,
    )
    tables = (
        "home_household",
        "home_zone",
        "home_device",
        "home_sensor",
        "home_device_capability",
        "home_contact",
        "home_reading",
        "home_sensor_state",
        "home_rule_state",
        "home_incident",
        "home_incident_signal",
        "home_simulation",
        "home_sim_device_state",
        "home_sim_receipt",
        "home_containment",
        "home_rate_window",
    )
    try:
        with home_engine.begin() as conn:
            conn.execute(_SET_TENANT, {"tenant_id": str(BETA)})
            conn.execute(text("SELECT set_config('zogo.app_id', 'home', true)"))
            conn.execute(text("SET LOCAL ROLE zogo_app_home"))
            for table in tables:
                status = conn.execute(
                    text(
                        "SELECT c.relrowsecurity, c.relforcerowsecurity "
                        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'app_home' AND c.relname = :table"
                    ),
                    {"table": table},
                ).one()
                assert status == (True, True), f"app_home.{table} must force RLS"
                visible = conn.execute(
                    text(
                        f"SELECT count(*) FROM app_home.{table} WHERE tenant_id = :tenant_id"  # noqa: S608
                    ),
                    {"tenant_id": str(ALPHA)},
                ).scalar_one()
                assert visible == 0, f"zogo_app_home crossed tenant scope for {table}"
    finally:
        home_engine.dispose()


def test_status_desk_cross_tenant_negative() -> None:
    """Status Desk tables force RLS, hide Tenant A from Tenant B, and deny cross-tenant writes.

    Needs both Alembic trees migrated (root, then ``apps/status-desk/domain/alembic.ini``).
    Everything runs in one transaction that is rolled back, so no row is left behind.
    """
    variable = "ZOGO_TEST_ADMIN_DATABASE_URL"
    url = os.environ.get(variable, "").strip()
    if not url:
        pytest.fail(f"{variable} is not set; these integration tests require it", pytrace=False)
    sd_engine = create_test_engine(
        normalize_database_url(url, variable=variable), hide_parameters=True
    )
    tables = ("component", "notice")
    component_id = uuid4()
    insert_component = text(
        "INSERT INTO app_status_desk.component "
        "(component_id, tenant_id, app_id, name, status, updated_at) "
        "VALUES (:cid, :tenant_id, :app_id, 'it', 'operational', now())"
    )
    try:
        with sd_engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(_SET_TENANT, {"tenant_id": str(ALPHA)})
                conn.execute(text("SELECT set_config('zogo.app_id', 'status_desk', true)"))
                conn.execute(text("SET LOCAL ROLE zogo_app_status_desk"))
                for table in tables:
                    status = conn.execute(
                        text(
                            "SELECT c.relrowsecurity, c.relforcerowsecurity "
                            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname::text = 'app_status_desk' AND c.relname::text = :t"
                        ),
                        {"t": table},
                    ).one()
                    assert status == (True, True), f"app_status_desk.{table} must force RLS"
                # Tenant A writes its own row under the matching tenant and app.
                conn.execute(
                    insert_component,
                    {"cid": component_id, "tenant_id": str(ALPHA), "app_id": "status_desk"},
                )
                # A different app scope in the same tenant sees nothing.
                conn.execute(text("SELECT set_config('zogo.app_id', 'home', true)"))
                for table in tables:
                    seen = conn.execute(
                        text(f"SELECT count(*) FROM app_status_desk.{table}")  # noqa: S608
                    ).scalar_one()
                    assert seen == 0, f"other app scope saw app_status_desk.{table}"
                # Tenant B with the right app sees no Tenant A row.
                conn.execute(text("SELECT set_config('zogo.app_id', 'status_desk', true)"))
                conn.execute(_SET_TENANT, {"tenant_id": str(BETA)})
                for table in tables:
                    seen = conn.execute(
                        text(
                            f"SELECT count(*) FROM app_status_desk.{table} "  # noqa: S608
                            "WHERE tenant_id = :tenant_id"
                        ),
                        {"tenant_id": str(ALPHA)},
                    ).scalar_one()
                    assert seen == 0, f"zogo_app_status_desk crossed tenant scope for {table}"
                assert (
                    conn.execute(
                        text(
                            "SELECT count(*) FROM app_status_desk.component WHERE component_id = :c"
                        ),
                        {"c": component_id},
                    ).scalar_one()
                    == 0
                )
                # Tenant B cannot update Tenant A's row: RLS hides it, so zero rows change.
                updated = conn.execute(
                    text("UPDATE app_status_desk.component SET status = 'outage' WHERE true")
                )
                assert updated.rowcount == 0
                # Tenant B cannot insert a row for Tenant A.
                with pytest.raises(DBAPIError):
                    with conn.begin_nested():
                        conn.execute(
                            insert_component,
                            {
                                "cid": uuid4(),
                                "tenant_id": str(ALPHA),
                                "app_id": "status_desk",
                            },
                        )
                # The app check rejects another app id even with a matching tenant.
                with pytest.raises(DBAPIError):
                    with conn.begin_nested():
                        conn.execute(
                            insert_component,
                            {"cid": uuid4(), "tenant_id": str(BETA), "app_id": "home"},
                        )
            finally:
                trans.rollback()
    finally:
        sd_engine.dispose()
