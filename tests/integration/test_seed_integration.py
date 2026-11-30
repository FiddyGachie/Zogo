"""Integration tests for the seed script and Tenant_Factory (task 4.3).

Run against a MIGRATED database (``alembic upgrade head`` done). They need
``ZOGO_TEST_DATABASE_URL`` (shared guard) and ``ZOGO_TEST_ADMIN_DATABASE_URL``, the migration role
URL. They write only the demo seed rows (``is_demo`` true) and roll back everything else.

The seed connects as the migration role and switches to ``zogo_platform`` with ``SET LOCAL ROLE``
inside its transaction. Reads here do the same, so every assertion is made under RLS.
All catalog SQL casts to text. Everything works through a session-mode pooler.
"""

from __future__ import annotations

# tenant-unseeded: creates the tenant through the factory under test
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.seed import constants
from platform_core.seed.runner import (
    SEED_ROLE,
    SeedRefusedError,
    enter_seed_role,
    seed_database,
)
from platform_core.tenants import create_tenant, scope_to_tenant
from sqlalchemy import Connection, Engine, text

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TEST_ENV = {"ZOGO_ENV": "test"}


def _require(variable: str) -> str:
    value = os.environ.get(variable, "").strip()
    if not value:
        pytest.fail(f"{variable} is not set; the seed integration tests require it", pytrace=False)
    return value


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = _require("ZOGO_TEST_ADMIN_DATABASE_URL")
    eng = create_test_engine(
        normalize_database_url(url, variable="ZOGO_TEST_ADMIN_DATABASE_URL"),
        hide_parameters=True,
    )
    with eng.connect() as conn:
        migrated = conn.execute(
            text("SELECT to_regclass('platform.tenant') IS NOT NULL")
        ).scalar_one()
    if not migrated:
        pytest.fail("platform.tenant is missing; run `alembic upgrade head` first", pytrace=False)
    try:
        yield eng
    finally:
        eng.dispose()


def _seeded_counts(conn: Connection) -> dict[str, int]:
    """Count the fixed seed rows as zogo_platform, one tenant scope at a time (RLS applies)."""
    enter_seed_role(conn)
    totals = {"tenant": 0, "membership": 0, "app_installation": 0}
    for tenant in constants.TENANTS:
        scope_to_tenant(conn, tenant.id)
        for table in totals:
            totals[table] += conn.execute(
                text(f"SELECT count(*) FROM platform.{table} WHERE id = ANY(:ids)"),  # noqa: S608
                {"ids": _ids_for(table)},
            ).scalar_one()
    return totals


def _ids_for(table: str) -> list[object]:
    if table == "tenant":
        return [t.id for t in constants.TENANTS]
    if table == "membership":
        return [m.id for m in constants.MEMBERSHIPS]
    return [i.id for i in constants.INSTALLATIONS]


def _counts(engine: Engine) -> dict[str, int]:
    with engine.begin() as conn:
        return _seeded_counts(conn)


def test_seed_creates_expected_rows_then_is_idempotent(engine: Engine) -> None:
    seed_database(engine, TEST_ENV)
    first = _counts(engine)
    assert first == {
        "tenant": len(constants.TENANTS),
        "membership": len(constants.MEMBERSHIPS),
        "app_installation": len(constants.INSTALLATIONS),
    }
    again = seed_database(engine, TEST_ENV)
    assert (again.tenants, again.memberships, again.installations) == (0, 0, 0)
    seed_database(engine, TEST_ENV)
    assert _counts(engine) == first


def test_seeded_tenants_are_demo_with_local_issuer(engine: Engine) -> None:
    seed_database(engine, TEST_ENV)
    with engine.begin() as conn:
        enter_seed_role(conn)
        for tenant in constants.TENANTS:
            scope_to_tenant(conn, tenant.id)
            row = conn.execute(
                text("SELECT name, is_demo FROM platform.tenant WHERE id = :id"), {"id": tenant.id}
            ).one()
            assert (row.name, row.is_demo) == (tenant.name, True)
            issuers = conn.execute(
                text("SELECT DISTINCT issuer FROM platform.membership")
            ).scalars()
            assert set(issuers) == {"zogo-local"}


def test_identity_lookup_returns_seeded_memberships(engine: Engine) -> None:
    seed_database(engine, TEST_ENV)
    with engine.begin() as conn:
        enter_seed_role(conn)
        sql = text("SELECT tenant_id, role FROM platform.memberships_for_subject(:i, :s)")
        alice = conn.execute(sql, {"i": "zogo-local", "s": "alice"}).all()
        dave = conn.execute(sql, {"i": "zogo-local", "s": "dave"}).all()
        other_issuer = conn.execute(sql, {"i": "https://idp.example", "s": "alice"}).all()
    assert [(r.tenant_id, r.role) for r in alice] == [(constants.TENANT_ALPHA_ID, "owner")]
    assert {r.tenant_id for r in dave} == {constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID}
    assert other_issuer == []


def test_seed_role_is_rls_enforced(engine: Engine) -> None:
    with engine.begin() as conn:
        enter_seed_role(conn)
        row = conn.execute(
            text(
                "SELECT current_user::text AS who, r.rolsuper::text AS su, "
                "r.rolbypassrls::text AS bypass FROM pg_roles r WHERE r.rolname = current_user"
            )
        ).one()
    assert (row.who, row.su, row.bypass) == (SEED_ROLE, "false", "false")


def test_tenant_scope_hides_other_tenant_rows(engine: Engine) -> None:
    seed_database(engine, TEST_ENV)
    with engine.begin() as conn:
        enter_seed_role(conn)
        scope_to_tenant(conn, constants.TENANT_ALPHA_ID)
        subjects = set(conn.execute(text("SELECT subject FROM platform.membership")).scalars())
        tenants = conn.execute(text("SELECT id FROM platform.tenant")).scalars().all()
    assert subjects == {"alice", "bob", "dave"}
    assert tenants == [constants.TENANT_ALPHA_ID]


def test_cross_tenant_insert_is_rejected_by_rls(engine: Engine) -> None:
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError) as caught, engine.begin() as conn:
        enter_seed_role(conn)
        scope_to_tenant(conn, constants.TENANT_ALPHA_ID)
        conn.execute(
            text(
                "INSERT INTO platform.membership (id, tenant_id, subject, issuer, role) "
                "VALUES (:id, :t, 'mallory', 'zogo-local', 'member')"
            ),
            {"id": uuid4(), "t": constants.TENANT_BETA_ID},
        )
    assert getattr(caught.value.orig, "sqlstate", None) == "42501"


def test_refused_environment_writes_nothing(engine: Engine) -> None:
    seed_database(engine, TEST_ENV)
    before = _counts(engine)
    for value in ("staging", "production"):
        with pytest.raises(SeedRefusedError):
            seed_database(engine, {"ZOGO_ENV": value})
    assert _counts(engine) == before


def test_factory_default_is_demo_false_and_existing_row_unchanged(engine: Engine) -> None:
    tenant_id = uuid4()
    conn = engine.connect()
    trans = conn.begin()
    try:
        enter_seed_role(conn)
        assert create_tenant(conn, tenant_id, "factory one") is True
        assert create_tenant(conn, tenant_id, "factory two", is_demo=True) is False
        row = conn.execute(
            text("SELECT name, is_demo FROM platform.tenant WHERE id = :id"), {"id": tenant_id}
        ).one()
        assert (row.name, row.is_demo) == ("factory one", False)
    finally:
        trans.rollback()
        conn.close()


def _run_script(env_name: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["ZOGO_MIGRATION_DATABASE_URL"] = _require("ZOGO_TEST_ADMIN_DATABASE_URL")
    env["ZOGO_ENV"] = env_name
    env["ZOGO_SKIP_DOTENV"] = "1"
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "zogo.scripts.seed"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_script_runs_twice_with_exit_zero_and_refuses_production(engine: Engine) -> None:
    first = _run_script("test")
    assert first.returncode == 0, first.stderr[-1000:]
    second = _run_script("test")
    assert second.returncode == 0, second.stderr[-1000:]
    assert "tenants=0 memberships=0 installations=0" in second.stdout
    before = _counts(engine)
    refused = _run_script("production")
    assert refused.returncode == 1
    assert _counts(engine) == before
    assert _require("ZOGO_TEST_ADMIN_DATABASE_URL") not in first.stdout + first.stderr
