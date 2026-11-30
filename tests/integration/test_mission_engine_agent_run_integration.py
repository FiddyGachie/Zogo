"""Database tests for revision ``mission_engine_0002`` (task 1.7). The USER runs them.

Covers what ``test_mission_engine_db_integration.py`` (task 1.4) and
``test_mission_engine_rls_catalog_integration.py`` (task 1.5) do not: the ``agent_run`` update-once
trigger, the column-level UPDATE grant, the same-scope parent foreign key, the
``tool_invocation.agent_run_id`` link and a zero-diff round trip across both mission-engine
revisions.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role); ``ZOGO_TEST_DATABASE_URL`` is
checked by tests/conftest.py. Session pooler compatible: every non-destructive test runs in one
transaction that is rolled back, switches role with ``SET LOCAL ROLE`` and sets the tenant and app
with ``set_config(..., true)``. Catalog values are cast to text. Only the round trip is
destructive; it needs ``ZOGO_ALLOW_DESTRUCTIVE_TESTS=1`` and refuses to run when
``platform.tenant`` holds a non-demo tenant.
"""

from __future__ import annotations

# tenant-unseeded: rolled back; mission/agent_run tables have no tenant FK
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration_support import alembic_must_succeed, create_test_engine, migrate_and_seed

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
INSUFFICIENT_PRIVILEGE = "42501"
FOREIGN_KEY_VIOLATION = "23503"
RAISE_EXCEPTION = "P0001"

_ROLES = {"cloud": "zogo_app_cloud", "home": "zogo_app_home"}

_MISSION = (
    "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
    "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
    "request_hash, deadline_at) VALUES (:m, :t, :a, 'reference_noop', 'objective', "
    "'queued', 'none', 'iss', 'sub', 'corr', :key, 'hash', now() + interval '1 day')"
)
_RUN = (
    "INSERT INTO platform.agent_run (agent_run_id, mission_id, tenant_id, app_id, agent_name, "
    "agent_id, parent_run_id) VALUES (:r, :m, :t, :a, 'agent', 'agent-1', :parent)"
)
_INVOCATION = (
    "INSERT INTO platform.tool_invocation (invocation_id, mission_id, tenant_id, app_id, "
    "agent_run_id, tool_name, status, error_code) "
    "VALUES (:i, :m, :t, :a, :r, 'reference_noop', 'failed', 'tool_timeout')"
)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    try:
        with eng.connect() as conn:
            present = conn.execute(text("SELECT to_regclass('platform.agent_run')")).scalar()
            conn.rollback()
        if present is None:
            pytest.fail(
                "platform.agent_run is missing: run `uv run alembic upgrade head` first",
                pytrace=False,
            )
        yield eng
    finally:
        eng.dispose()


@contextmanager
def _tx(engine: Engine) -> Iterator[Connection]:
    """One transaction that is always rolled back."""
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


def _attempt(conn: Connection, sql: str, params: dict[str, Any] | None = None) -> str | None:
    """Run ``sql`` in a savepoint. Return the SQLSTATE of the failure, or None on success."""
    conn.exec_driver_sql("SAVEPOINT attempt")
    try:
        conn.execute(text(sql), params or {})
    except DBAPIError as exc:
        conn.exec_driver_sql("ROLLBACK TO SAVEPOINT attempt")
        return str(getattr(exc.orig, "sqlstate", None))
    conn.exec_driver_sql("RELEASE SAVEPOINT attempt")
    return None


def _run_as(
    conn: Connection, app: str, tenant: UUID, sql: str, params: dict[str, Any]
) -> str | None:
    """Run one statement as the app role under the given tenant and app scope."""
    _scope(conn, tenant, app)
    conn.exec_driver_sql(f"SET LOCAL ROLE {_ROLES[app]}")
    try:
        return _attempt(conn, sql, params)
    finally:
        conn.exec_driver_sql("RESET ROLE")


def _seed_mission(conn: Connection, tenant: UUID, app: str) -> UUID:
    mission = uuid4()
    state = _run_as(
        conn, app, tenant, _MISSION, {"m": mission, "t": tenant, "a": app, "key": uuid4().hex}
    )
    assert state is None, f"mission seed failed with SQLSTATE {state}"
    return mission


def _run_params(
    mission: UUID, tenant: UUID, app: str, run: UUID, parent: UUID | None = None
) -> dict[str, Any]:
    return {"r": run, "m": mission, "t": tenant, "a": app, "parent": parent}


def _seed_run(
    conn: Connection, tenant: UUID, app: str, mission: UUID, parent: UUID | None = None
) -> UUID:
    run = uuid4()
    state = _run_as(conn, app, tenant, _RUN, _run_params(mission, tenant, app, run, parent))
    assert state is None, f"agent_run seed failed with SQLSTATE {state}"
    return run


# --------------------------------------------------------------------------- update-once


def test_update_once_accepts_the_first_end_of_run_update_and_refuses_a_second(
    engine: Engine,
) -> None:
    with _tx(engine) as conn:
        tenant = uuid4()
        mission = _seed_mission(conn, tenant, "cloud")
        run = _seed_run(conn, tenant, "cloud", mission)
        params = {"r": run}
        # An update that leaves ended_at NULL is refused by the trigger.
        assert (
            _run_as(
                conn,
                "cloud",
                tenant,
                "UPDATE platform.agent_run SET outcome = 'ok' WHERE agent_run_id = :r",
                params,
            )
            == RAISE_EXCEPTION
        )
        first = (
            "UPDATE platform.agent_run SET ended_at = now(), outcome = 'completed', "
            "tokens_in = 3, tokens_out = 5, error_code = NULL WHERE agent_run_id = :r"
        )
        assert _run_as(conn, "cloud", tenant, first, params) is None
        second = (
            "UPDATE platform.agent_run SET ended_at = now(), outcome = 'failed' "
            "WHERE agent_run_id = :r"
        )
        assert _run_as(conn, "cloud", tenant, second, params) == RAISE_EXCEPTION
        _scope(conn, tenant, "cloud")
        conn.exec_driver_sql("SET LOCAL ROLE zogo_app_cloud")
        row = conn.execute(
            text(
                "SELECT outcome::text, tokens_in::text, (ended_at IS NOT NULL)::text "
                "FROM platform.agent_run WHERE agent_run_id = :r"
            ),
            params,
        ).one()
        conn.exec_driver_sql("RESET ROLE")
        assert tuple(row) == ("completed", "3", "true")


def test_empty_scope_returns_no_agent_run_rows_instead_of_a_cast_error(engine: Engine) -> None:
    with _tx(engine) as conn:
        tenant = uuid4()
        mission = _seed_mission(conn, tenant, "cloud")
        _seed_run(conn, tenant, "cloud", mission)
        _scope(conn, None, None)  # empty strings, as a pooled connection can leave them
        for table in ("agent_run", "tool_invocation"):
            conn.exec_driver_sql("SET LOCAL ROLE zogo_app_cloud")
            count = conn.execute(
                text(f"SELECT count(*)::text FROM platform.{table}")  # noqa: S608
            ).scalar_one()
            conn.exec_driver_sql("RESET ROLE")
            assert count == "0"


# ------------------------------------------------------------------- column-level grant


def test_update_of_a_column_outside_the_grant_is_refused_with_42501(engine: Engine) -> None:
    with _tx(engine) as conn:
        tenant = uuid4()
        mission = _seed_mission(conn, tenant, "cloud")
        run = _seed_run(conn, tenant, "cloud", mission)
        for column, value in (
            ("agent_name", "'other'"),
            ("agent_id", "'other'"),
            ("parent_run_id", "NULL"),
            ("tenant_id", f"'{uuid4()}'::uuid"),
            ("started_at", "now()"),
        ):
            state = _run_as(
                conn,
                "cloud",
                tenant,
                f"UPDATE platform.agent_run SET {column} = {value} "  # noqa: S608
                "WHERE agent_run_id = :r",
                {"r": run},
            )
            assert state == INSUFFICIENT_PRIVILEGE, column
        for sql in (
            "DELETE FROM platform.agent_run WHERE agent_run_id = :r",
            "TRUNCATE platform.agent_run",
        ):
            state = _run_as(conn, "cloud", tenant, sql, {"r": run})
            assert state == INSUFFICIENT_PRIVILEGE, sql


# ----------------------------------------------------------------------- parent scope


def test_parent_run_in_another_mission_tenant_or_app_is_refused(engine: Engine) -> None:
    with _tx(engine) as conn:
        tenant, other_tenant = uuid4(), uuid4()
        mission = _seed_mission(conn, tenant, "cloud")
        parent = _seed_run(conn, tenant, "cloud", mission)

        # Same scope, parent in the same mission: accepted.
        child = uuid4()
        state = _run_as(
            conn,
            "cloud",
            tenant,
            _RUN,
            _run_params(mission, tenant, "cloud", child, parent),
        )
        assert state is None

        # Another mission, same tenant and app.
        second_mission = _seed_mission(conn, tenant, "cloud")
        state = _run_as(
            conn,
            "cloud",
            tenant,
            _RUN,
            _run_params(second_mission, tenant, "cloud", uuid4(), parent),
        )
        assert state == FOREIGN_KEY_VIOLATION, "another mission"

        # Another tenant, same app.
        foreign_mission = _seed_mission(conn, other_tenant, "cloud")
        state = _run_as(
            conn,
            "cloud",
            other_tenant,
            _RUN,
            _run_params(foreign_mission, other_tenant, "cloud", uuid4(), parent),
        )
        assert state == FOREIGN_KEY_VIOLATION, "another tenant"

        # Another app, same tenant.
        home_mission = _seed_mission(conn, tenant, "home")
        state = _run_as(
            conn,
            "home",
            tenant,
            _RUN,
            _run_params(home_mission, tenant, "home", uuid4(), parent),
        )
        assert state == FOREIGN_KEY_VIOLATION, "another app"


# --------------------------------------------------------------------- tool_invocation


def test_tool_invocation_links_to_its_run_and_refuses_a_run_of_another_mission(
    engine: Engine,
) -> None:
    with _tx(engine) as conn:
        tenant = uuid4()
        mission = _seed_mission(conn, tenant, "cloud")
        run = _seed_run(conn, tenant, "cloud", mission)
        invocation = uuid4()
        state = _run_as(
            conn,
            "cloud",
            tenant,
            _INVOCATION,
            {"i": invocation, "m": mission, "t": tenant, "a": "cloud", "r": run},
        )
        assert state is None
        _scope(conn, tenant, "cloud")
        conn.exec_driver_sql("SET LOCAL ROLE zogo_app_cloud")
        row = conn.execute(
            text(
                "SELECT i.agent_run_id::text, i.error_code::text, r.agent_id::text "
                "FROM platform.tool_invocation i JOIN platform.agent_run r "
                "ON r.agent_run_id = i.agent_run_id WHERE i.invocation_id = :i"
            ),
            {"i": invocation},
        ).one()
        conn.exec_driver_sql("RESET ROLE")
        assert tuple(row) == (str(run), "tool_timeout", "agent-1")

        other_mission = _seed_mission(conn, tenant, "cloud")
        state = _run_as(
            conn,
            "cloud",
            tenant,
            _INVOCATION,
            {"i": uuid4(), "m": other_mission, "t": tenant, "a": "cloud", "r": run},
        )
        assert state == FOREIGN_KEY_VIOLATION


# -------------------------------------------------------------------------- round trip


def _snapshot(conn: Connection) -> list[str]:
    """Catalog description of the platform schema. Every value is cast with ::text or format()."""
    queries = {
        "relation": "SELECT format('%s kind=%s owner=%s rls=%s force=%s acl=%s', c.relname::text, "
        "c.relkind::text, pg_get_userbyid(c.relowner)::text, c.relrowsecurity::text, "
        "c.relforcerowsecurity::text, c.relacl::text) FROM pg_class c "
        "WHERE c.relnamespace = 'platform'::regnamespace AND c.relkind::text IN ('r','p')",
        "column": "SELECT format('%s.%s %s notnull=%s default=%s acl=%s', c.relname::text, "
        "a.attname::text, format_type(a.atttypid, a.atttypmod), a.attnotnull::text, "
        "pg_get_expr(d.adbin, d.adrelid), a.attacl::text) FROM pg_attribute a "
        "JOIN pg_class c ON c.oid = a.attrelid "
        "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
        "WHERE c.relnamespace = 'platform'::regnamespace AND c.relkind::text = 'r' "
        "AND a.attnum > 0 AND NOT a.attisdropped",
        "constraint": "SELECT format('%s %s %s', c.relname::text, k.conname::text, "
        "pg_get_constraintdef(k.oid)) FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
        "WHERE c.relnamespace = 'platform'::regnamespace",
        "index": "SELECT indexdef FROM pg_indexes WHERE schemaname::text = 'platform'",
        "policy": "SELECT format('%s %s %s %s %s %s %s', tablename::text, policyname::text, "
        "permissive::text, cmd::text, roles::text, qual, with_check) FROM pg_policies "
        "WHERE schemaname::text = 'platform'",
        "trigger": "SELECT format('%s %s', c.relname::text, pg_get_triggerdef(t.oid)) "
        "FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE c.relnamespace = 'platform'::regnamespace AND NOT t.tgisinternal",
        "function": "SELECT format('%s owner=%s acl=%s', pg_get_functiondef(p.oid), "
        "pg_get_userbyid(p.proowner)::text, p.proacl::text) FROM pg_proc p "
        "WHERE p.pronamespace = 'platform'::regnamespace",
    }
    lines: list[str] = []
    for name, sql in queries.items():
        lines.extend(f"{name}: {row}" for row in sorted(conn.execute(text(sql)).scalars().all()))
    return lines


def _exists(conn: Connection, relation: str) -> bool:
    found = conn.execute(text("SELECT to_regclass(:r)::text"), {"r": relation}).scalar()
    conn.rollback()
    return found is not None


@pytest.mark.migration_roundtrip
def test_round_trip_across_both_revisions_leaves_zero_diff(engine: Engine) -> None:
    """head -> mission_engine_0001 -> head, then head -> platform_0002 -> head, no catalog diff."""
    if os.environ.get("ZOGO_ALLOW_DESTRUCTIVE_TESTS") != "1":
        pytest.fail(
            "ZOGO_ALLOW_DESTRUCTIVE_TESTS=1 is required: the round trip downgrades to "
            "platform_0002, which drops the mission, cloud and home tables",
            pytrace=False,
        )
    with engine.connect() as conn:
        real = conn.execute(
            text("SELECT count(*) FROM platform.tenant WHERE NOT is_demo")
        ).scalar_one()
        conn.rollback()
    if real:
        pytest.fail(
            "platform.tenant holds non-demo tenants; refusing the round trip", pytrace=False
        )
    try:
        alembic_must_succeed("upgrade", "head")
        with engine.connect() as conn:
            before = _snapshot(conn)
            conn.rollback()
        assert any(
            line.startswith("trigger:") and "trg_agent_run_update_once" in line for line in before
        )

        alembic_must_succeed("downgrade", "mission_engine_0001")
        with engine.connect() as conn:
            assert not _exists(conn, "platform.agent_run")
            assert not _exists(conn, "platform.tool_invocation")
            assert _exists(conn, "platform.mission")
            leftover = conn.execute(
                text(
                    "SELECT count(*) FROM pg_proc WHERE proname::text = 'trg_agent_run_update_once'"
                )
            ).scalar_one()
            conn.rollback()
        assert leftover == 0
        alembic_must_succeed("upgrade", "head")
        with engine.connect() as conn:
            assert _snapshot(conn) == before
            conn.rollback()

        alembic_must_succeed("downgrade", "platform_0002")
        with engine.connect() as conn:
            assert not _exists(conn, "platform.mission")
            assert not _exists(conn, "platform.agent_run")
        alembic_must_succeed("upgrade", "head")
        with engine.connect() as conn:
            assert _snapshot(conn) == before
            conn.rollback()
        alembic_must_succeed("upgrade", "head")  # a second upgrade is a no-op
    finally:
        migrate_and_seed()
