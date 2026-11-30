"""Integration tests for the initial migration, roles, RLS and identity lookup (task 4.2).

These run Alembic against a REAL database and include ``downgrade base``, which drops the
``platform``, ``app_cloud`` and ``app_home`` schemas. They therefore need:

* ``ZOGO_TEST_DATABASE_URL`` (the shared integration-test guard, see tests/conftest.py),
* ``ZOGO_TEST_ADMIN_DATABASE_URL``: the migration/admin role URL of a database you may reset,
* ``ZOGO_ALLOW_DESTRUCTIVE_TESTS=1``: explicit consent to run ``downgrade base``.

Missing prerequisites fail the test with a message naming the variable (never skipped). The tests
refuse to run if ``platform.tenant`` holds a non-demo tenant. ``ZOGO_DB_PASSWORD_*`` are removed
from the Alembic subprocess environment, so role passwords are not touched by the tests; re-run
``alembic upgrade head`` with the passwords afterwards if roles had been given logins.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from tests.integration_support import alembic_must_succeed, create_test_engine, migrate_and_seed

pytestmark = [pytest.mark.integration, pytest.mark.migration_roundtrip]

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ("platform", "app_cloud", "app_home")
APP_ROLES = ("zogo_platform", "zogo_app_cloud", "zogo_app_home", "zogo_identity_lookup")
INSUFFICIENT_PRIVILEGE = "42501"


def _require(variable: str) -> str:
    value = os.environ.get(variable, "").strip()
    if not value:
        pytest.fail(
            f"{variable} is not set; the migration integration tests require it", pytrace=False
        )
    return value


def _must_succeed(*args: str) -> str:
    return alembic_must_succeed(*args)


@pytest.fixture(scope="module")
def admin_engine() -> Iterator[Engine]:
    url = _require("ZOGO_TEST_ADMIN_DATABASE_URL")
    if os.environ.get("ZOGO_ALLOW_DESTRUCTIVE_TESTS") != "1":
        pytest.fail(
            "ZOGO_ALLOW_DESTRUCTIVE_TESTS=1 is required: these tests run `alembic downgrade base`",
            pytrace=False,
        )
    engine = create_test_engine(
        normalize_database_url(url, variable="ZOGO_TEST_ADMIN_DATABASE_URL"),
        hide_parameters=True,
    )
    with engine.connect() as conn:
        exists = conn.execute(
            text("SELECT to_regclass('platform.tenant') IS NOT NULL")
        ).scalar_one()
        if exists:
            real = conn.execute(
                text("SELECT count(*) FROM platform.tenant WHERE NOT is_demo")
            ).scalar_one()
            if real:
                pytest.fail(
                    "platform.tenant holds non-demo tenants; refusing to run downgrade base",
                    pytrace=False,
                )
    try:
        yield engine
    finally:
        engine.dispose()


def snapshot(conn: Connection) -> list[str]:
    """Deterministic description of everything the migration creates (a catalog 'dump')."""
    params = {"schemas": list(SCHEMAS)}
    # Catalog columns of type "char", name, boolean and aclitem[] have no unambiguous `||` with
    # text on PostgreSQL 17, so every value goes through format() / an explicit ::text cast.
    queries = {
        "schema": "SELECT format('%s owner=%s acl=%s', n.nspname::text, "
        "pg_get_userbyid(n.nspowner)::text, n.nspacl::text) "
        "FROM pg_namespace n WHERE n.nspname::text = ANY(:schemas)",
        "column": "SELECT format('%s.%s.%s %s null=%s default=%s', table_schema::text, "
        "table_name::text, column_name::text, data_type::text, is_nullable::text, "
        "column_default::text) "
        "FROM information_schema.columns WHERE table_schema::text = ANY(:schemas)",
        "relation": "SELECT format('%s.%s kind=%s owner=%s rls=%s force=%s acl=%s', "
        "n.nspname::text, c.relname::text, c.relkind::text, pg_get_userbyid(c.relowner)::text, "
        "c.relrowsecurity::text, c.relforcerowsecurity::text, c.relacl::text) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname::text = ANY(:schemas)",
        "column_acl": "SELECT format('%s.%s.%s %s', n.nspname::text, c.relname::text, "
        "a.attname::text, a.attacl::text) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname::text = ANY(:schemas) AND a.attacl IS NOT NULL",
        "constraint": "SELECT format('%s.%s %s %s', n.nspname::text, c.relname::text, "
        "k.conname::text, pg_get_constraintdef(k.oid)) "
        "FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname::text = ANY(:schemas)",
        "index": "SELECT indexdef::text FROM pg_indexes WHERE schemaname::text = ANY(:schemas)",
        "policy": "SELECT format('%s.%s %s %s %s %s %s', schemaname::text, tablename::text, "
        "policyname::text, cmd::text, roles::text, qual, with_check) "
        "FROM pg_policies WHERE schemaname::text = ANY(:schemas)",
        "function": "SELECT format('%s owner=%s acl=%s', pg_get_functiondef(p.oid), "
        "pg_get_userbyid(p.proowner)::text, p.proacl::text) FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname::text = ANY(:schemas)",
        "default_acl": "SELECT format('%s %s %s', n.nspname::text, d.defaclobjtype::text, "
        "d.defaclacl::text) FROM pg_default_acl d LEFT JOIN pg_namespace n "
        "ON n.oid = d.defaclnamespace WHERE n.nspname::text = ANY(:schemas)",
        "role": "SELECT format('%s super=%s bypass=%s createdb=%s createrole=%s inherit=%s "
        "login=%s', rolname::text, rolsuper::text, rolbypassrls::text, rolcreatedb::text, "
        "rolcreaterole::text, rolinherit::text, rolcanlogin::text) FROM pg_roles "
        "WHERE rolname::text IN ('zogo_platform','zogo_app_cloud','zogo_app_home',"
        "'zogo_identity_lookup')",
    }
    lines: list[str] = []
    for name, sql in queries.items():
        rows = conn.execute(text(sql), params if ":schemas" in sql else {}).scalars().all()
        lines.extend(f"{name}: {row}" for row in sorted(rows))
    return lines


@pytest.fixture(scope="module")
def migrated(admin_engine: Engine) -> Iterator[None]:
    heads = _must_succeed("heads").strip().splitlines()
    assert len([h for h in heads if h.strip()]) == 1, f"expected one head, got {heads}"
    try:
        _must_succeed("downgrade", "base")
        _must_succeed("upgrade", "head")
        with admin_engine.connect() as conn:
            first = snapshot(conn)
        _must_succeed("upgrade", "head")  # second run: nothing to do
        _must_succeed("downgrade", "base")
        _must_succeed("upgrade", "head")
        with admin_engine.connect() as conn:
            last = snapshot(conn)
        assert first == last, "schema snapshot differs between first and last upgrade"
        assert first, "snapshot is empty"
        yield
    finally:
        migrate_and_seed()  # downgrade removed the demo seed; restore it for later modules


def test_roundtrip_leaves_zero_diff(migrated: None) -> None:
    """The fixture asserts upgrade, upgrade, downgrade, upgrade give an identical snapshot."""


def test_rls_enabled_and_forced_on_every_tenant_table(migrated: None, admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT n.nspname::text || '.' || c.relname::text, c.relrowsecurity, "
                "c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname::text = ANY(:s) AND c.relkind = 'r' AND EXISTS ("
                "SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid "
                "AND a.attname IN ('tenant_id') AND NOT a.attisdropped)"
            ),
            {"s": list(SCHEMAS)},
        ).all()
    names = {r[0] for r in rows}
    assert {"platform.membership", "platform.app_installation", "platform.audit_event"} <= names
    for name, enabled, forced in rows:
        assert enabled, f"RLS not enabled on {name}"
        assert forced, f"RLS not forced on {name}"


def test_roles_are_unprivileged_and_not_the_migration_role(
    migrated: None, admin_engine: Engine
) -> None:
    with admin_engine.connect() as conn:
        current = conn.execute(text("SELECT current_user")).scalar_one()
        assert current not in APP_ROLES
        rows = conn.execute(
            text(
                "SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolinherit "
                "FROM pg_roles WHERE rolname::text = ANY(:r)"
            ),
            {"r": list(APP_ROLES)},
        ).all()
    assert {r[0] for r in rows} == set(APP_ROLES)
    for name, *flags in rows:
        assert not any(flags), f"{name} has a forbidden attribute: {flags}"


def _denied(conn: Connection, role: str, sql: str) -> bool:
    """True when ``sql`` run as ``role`` fails with SQLSTATE 42501."""
    conn.exec_driver_sql("SAVEPOINT probe")
    try:
        conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
        conn.execute(text(sql)).all()
    except (ProgrammingError, DBAPIError) as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        conn.exec_driver_sql("ROLLBACK TO SAVEPOINT probe")
        if sqlstate == INSUFFICIENT_PRIVILEGE:
            return True
        raise
    conn.exec_driver_sql("ROLLBACK TO SAVEPOINT probe")
    return False


def test_app_roles_cannot_reach_each_others_schema(migrated: None, admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.exec_driver_sql("CREATE TABLE app_home.probe (id int)")
            conn.exec_driver_sql("CREATE TABLE app_cloud.probe (id int)")
            assert _denied(conn, "zogo_app_cloud", "SELECT * FROM app_home.probe")
            assert _denied(conn, "zogo_app_home", "SELECT * FROM app_cloud.probe")
            assert not _denied(conn, "zogo_app_cloud", "SELECT * FROM app_cloud.probe")
            assert not _denied(conn, "zogo_app_home", "SELECT * FROM app_home.probe")
            # mission_engine_0001 grants the app roles SELECT, INSERT on audit_event (append-only).
            assert _denied(
                conn, "zogo_app_cloud", "UPDATE platform.audit_event SET action = action"
            )
            assert _denied(conn, "zogo_app_cloud", "DELETE FROM platform.audit_event")
        finally:
            trans.rollback()


def test_identity_lookup_privileges(migrated: None, admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.exec_driver_sql("CREATE TABLE app_cloud.probe (id int)")
            denied_for_lookup = (
                "SELECT * FROM platform.app_installation",
                "SELECT * FROM platform.audit_event",
                "SELECT * FROM app_cloud.probe",
                "SELECT * FROM app_home.probe_missing",
                "SELECT id FROM platform.membership",
                "SELECT created_at FROM platform.membership",
                "SELECT created_at FROM platform.tenant",
                "SELECT is_demo FROM platform.tenant",
            )
            for sql in denied_for_lookup:
                assert _denied(conn, "zogo_identity_lookup", sql), sql
            # mission-engine decision 2: app roles may EXECUTE the lookup function.
            for role in ("zogo_app_cloud", "zogo_app_home"):
                assert not _denied(
                    conn, role, "SELECT * FROM platform.memberships_for_subject('i', 's')"
                ), role
            for role in ("anon", "authenticated", "service_role"):
                exists = conn.execute(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
                ).first()
                if exists:
                    assert _denied(
                        conn, role, "SELECT * FROM platform.memberships_for_subject('i', 's')"
                    ), role
            public_grants = conn.execute(
                text(
                    "SELECT count(*) FROM pg_proc p, LATERAL aclexplode(p.proacl) a "
                    "WHERE p.proname = 'memberships_for_subject' AND a.grantee = 0"
                )
            ).scalar_one()
            assert public_grants == 0
            row = conn.execute(
                text(
                    "SELECT pg_get_userbyid(proowner), prosecdef, proconfig::text "
                    "FROM pg_proc WHERE proname = 'memberships_for_subject'"
                )
            ).one()
            assert row[0] == "zogo_identity_lookup"
            assert row[1] is True
            assert "search_path=platform, pg_temp" in row[2]
        finally:
            trans.rollback()


def test_provider_roles_have_no_privileges_on_zogo_objects(
    migrated: None, admin_engine: Engine
) -> None:
    with admin_engine.connect() as conn:
        present = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT rolname FROM pg_roles "
                    "WHERE rolname IN ('anon','authenticated','service_role')"
                )
            )
        ]
        if not present:
            pytest.skip("provider roles anon/authenticated/service_role absent (plain Postgres)")
        for role in present:
            leaked = conn.execute(
                text(
                    "SELECT c.relnamespace::regnamespace::text || '.' || c.relname::text "
                    "FROM pg_class c WHERE c.relnamespace::regnamespace::text "
                    "IN ('platform','app_cloud','app_home') AND c.relkind IN ('r','p','v','S') "
                    "AND (has_table_privilege(:r, c.oid, 'SELECT,INSERT,UPDATE,DELETE,"
                    "TRUNCATE,REFERENCES,TRIGGER') OR (c.relkind = 'S' AND "
                    "has_sequence_privilege(:r, c.oid, 'USAGE,SELECT,UPDATE')))"
                ),
                {"r": role},
            ).all()
            assert leaked == [], (role, leaked)
            funcs = conn.execute(
                text(
                    "SELECT p.oid::regprocedure::text FROM pg_proc p "
                    "WHERE p.pronamespace::regnamespace::text "
                    "IN ('platform','app_cloud','app_home') "
                    "AND has_function_privilege(:r, p.oid, 'EXECUTE')"
                ),
                {"r": role},
            ).all()
            assert funcs == [], (role, funcs)
            schemas = conn.execute(
                text(
                    "SELECT n.nspname FROM pg_namespace n WHERE n.nspname IN "
                    "('platform','app_cloud','app_home') AND "
                    "has_schema_privilege(:r, n.oid, 'USAGE,CREATE')"
                ),
                {"r": role},
            ).all()
            assert schemas == [], (role, schemas)


def test_identity_lookup_returns_only_the_requested_identity(
    migrated: None, admin_engine: Engine
) -> None:
    t1, t2 = uuid4(), uuid4()
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.exec_driver_sql("SET LOCAL ROLE zogo_platform")
            for tenant, name in ((t1, "one"), (t2, "two")):
                conn.execute(
                    text("SELECT set_config('zogo.tenant_id', :t, true)"), {"t": str(tenant)}
                )
                conn.execute(
                    text("INSERT INTO platform.tenant (id, name) VALUES (:i, :n)"),
                    {"i": tenant, "n": name},
                )
                for issuer, subject, role in (
                    ("iss-a", "sub-1", "owner"),
                    ("iss-b", "sub-1", "member"),
                    ("iss-a", "sub-2", "viewer"),
                ):
                    conn.execute(
                        text(
                            "INSERT INTO platform.membership "
                            "(id, tenant_id, subject, issuer, role) "
                            "VALUES (:id, :t, :s, :i, :r)"
                        ),
                        {"id": uuid4(), "t": tenant, "s": subject, "i": issuer, "r": role},
                    )
            conn.execute(text("SELECT set_config('zogo.tenant_id', '', true)"))
            found = conn.execute(
                text(
                    "SELECT tenant_id, tenant_name, role "
                    "FROM platform.memberships_for_subject(:i, :s)"
                ),
                {"i": "iss-a", "s": "sub-1"},
            ).all()
            assert {(r[0], r[1], r[2]) for r in found} == {
                (t1, "one", "owner"),
                (t2, "two", "owner"),
            }
            none = conn.execute(
                text("SELECT * FROM platform.memberships_for_subject('iss-a', 'nobody')")
            ).all()
            assert none == []
            visible = conn.execute(text("SELECT count(*) FROM platform.membership")).scalar_one()
            assert visible == 0  # direct reads without a tenant setting stay closed
        finally:
            trans.rollback()
