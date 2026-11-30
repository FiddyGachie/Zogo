"""Catalog and RLS-only checks for revision ``mission_engine_0001`` (task 1.5). The USER runs them.

These add to ``test_mission_engine_db_integration.py`` (task 1.4) without repeating it: 1.4
covers triggers, append-only events, grants, dispatch functions, the cross-tenant matrix through
the app roles and the migration round trip. This file covers the catalog state of RLS, the policy
on its own (as ``zogo_app_cloud``, a NOBYPASSRLS role that holds the grants, so only the policy
can hide a row; the connection role has BYPASSRLS on Supabase), ``state_reason`` and the
``audit_event`` columns.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role); ``ZOGO_TEST_DATABASE_URL`` is
checked by tests/conftest.py. Session pooler compatible: one transaction per test, rolled back,
``set_config(..., true)`` only, catalog values cast to text. Nothing is destructive.
"""

from __future__ import annotations

# tenant-unseeded: rolled back; mission tables have no tenant FK
import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
CHECK_VIOLATION = "23514"
APP_ROLE = "zogo_app_cloud"  # NOBYPASSRLS: FORCE RLS and the policy apply to it
MISSION_TABLES = (
    "mission",
    "mission_task",
    "mission_task_dependency",
    "mission_event",
    "mission_dispatch",
    "mission_required_rule",
    "policy_rule",
    "mission_idempotency",
    "policy_decision",
    "approval",
    "action_intent",
    "action_receipt",
    "evidence_item",
    "verification_check",
)
_MISSION_INSERT = (
    "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
    "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
    "request_hash, deadline_at) VALUES (:m, :t, :a, 'reference_noop', 'objective', "
    "'queued', :reason, 'iss', 'sub', 'corr', :key, 'hash', now() + interval '1 day')"
)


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
def _tx(engine: Engine) -> Iterator[Connection]:
    conn = engine.connect()
    trans = conn.begin()
    try:
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _scope(conn: Connection, tenant: UUID | None, app: str | None) -> None:
    conn.execute(
        text("SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"),
        {"t": "" if tenant is None else str(tenant), "a": app or ""},
    )


def _insert_mission(conn: Connection, tenant: UUID, app: str, reason: str = "none") -> str | None:
    """Insert as the current role inside a savepoint. Return the SQLSTATE or None."""
    conn.exec_driver_sql("SAVEPOINT attempt")
    try:
        conn.execute(
            text(_MISSION_INSERT),
            {"m": uuid4(), "t": tenant, "a": app, "reason": reason, "key": uuid4().hex},
        )
    except DBAPIError as exc:
        conn.exec_driver_sql("ROLLBACK TO SAVEPOINT attempt")
        return str(getattr(exc.orig, "sqlstate", None))
    conn.exec_driver_sql("RELEASE SAVEPOINT attempt")
    return None


def test_rls_is_enabled_forced_and_scoped_on_every_mission_table(engine: Engine) -> None:
    with _tx(engine) as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname::text, c.relrowsecurity::text, c.relforcerowsecurity::text "
                "FROM pg_class c WHERE c.relnamespace = 'platform'::regnamespace "
                "AND c.relname::text = ANY(:tables)"
            ),
            {"tables": list(MISSION_TABLES)},
        ).all()
        assert {r[0] for r in rows} == set(MISSION_TABLES)
        for name, enabled, forced in rows:
            assert (enabled, forced) == ("true", "true"), name
        policies = conn.execute(
            text(
                "SELECT tablename::text, permissive::text, qual::text, with_check::text "
                "FROM pg_policies WHERE schemaname::text = 'platform' "
                "AND policyname::text = 'tenant_app_isolation' AND tablename::text = ANY(:tables)"
            ),
            {"tables": list(MISSION_TABLES)},
        ).all()
        assert {p[0] for p in policies} == set(MISSION_TABLES)
        for table, permissive, qual, check in policies:
            assert permissive == "PERMISSIVE", table
            for expression in (qual, check):
                assert "zogo.tenant_id" in expression, table
                assert "zogo.app_id" in expression, table  # both keys, or no row is visible
        restrictive = conn.execute(
            text(
                "SELECT permissive::text, qual::text FROM pg_policies "
                "WHERE schemaname::text = 'platform' AND tablename::text = 'audit_event' "
                "AND policyname::text = 'audit_event_app_scope'"
            )
        ).all()
        assert [(r[0], "zogo.app_id" in r[1]) for r in restrictive] == [("RESTRICTIVE", True)]


def test_policy_alone_returns_zero_rows_for_a_mismatched_tenant_or_app(engine: Engine) -> None:
    """Run as a NOBYPASSRLS app role, so only the policy can hide the row.

    The connection role (``postgres`` on Supabase) has BYPASSRLS, and FORCE RLS does not apply to
    such a role. ``SET LOCAL ROLE zogo_app_cloud`` (grants exist from mission_engine_0001) makes
    the policy the only thing that decides what is visible.
    """
    tenant, other_tenant = uuid4(), uuid4()
    with _tx(engine) as conn:
        conn.exec_driver_sql(f"SET LOCAL ROLE {APP_ROLE}")
        _scope(conn, tenant, "cloud")
        assert _insert_mission(conn, tenant, "cloud") is None
        count = "SELECT count(*) FROM platform.mission"
        assert conn.execute(text(count)).scalar_one() == 1  # control: matching scope sees it
        for scoped_tenant, scoped_app in (
            (other_tenant, "cloud"),  # wrong tenant, right app
            (tenant, "home"),  # right tenant, wrong app
            (other_tenant, "home"),
            (None, "cloud"),  # unset tenant
            (tenant, None),  # unset app
            (None, None),
        ):
            _scope(conn, scoped_tenant, scoped_app)
            assert conn.execute(text(count)).scalar_one() == 0, (scoped_tenant, scoped_app)
        _scope(conn, other_tenant, "cloud")
        assert _insert_mission(conn, tenant, "cloud") == "42501"  # WITH CHECK refuses the write


def test_state_reason_check_accepts_terminal_hook_failed_and_refuses_unknown(
    engine: Engine,
) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        _scope(conn, tenant, "cloud")
        for reason in ("none", "terminal_hook_failed", "approval_requested", "approval_approved"):
            assert _insert_mission(conn, tenant, "cloud", reason) is None, reason
        assert _insert_mission(conn, tenant, "cloud", "not_a_reason") == CHECK_VIOLATION
        assert _insert_mission(conn, tenant, "cloud", "created") == CHECK_VIOLATION
        defaults = conn.execute(
            text(
                "SELECT column_default::text FROM information_schema.columns "
                "WHERE table_schema::text = 'platform' AND table_name::text = 'mission' "
                "AND column_name::text = 'terminal_hook_failures'"
            )
        ).scalar_one()
        assert defaults == "0"


def test_audit_event_has_app_and_mission_columns_and_issuer_columns(engine: Engine) -> None:
    with _tx(engine) as conn:
        columns = set(
            conn.execute(
                text(
                    "SELECT column_name::text FROM information_schema.columns "
                    "WHERE table_schema::text = 'platform' AND table_name::text = 'audit_event'"
                )
            )
            .scalars()
            .all()
        )
        assert {"app_id", "mission_id", "actor_kind"} <= columns
        assert any(name.endswith("_issuer") for name in columns)
