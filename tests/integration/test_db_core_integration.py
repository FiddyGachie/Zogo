"""Integration tests for platform_core.db (task 4.1).

They need PostgreSQL 15+ reachable through ZOGO_TEST_DATABASE_URL.

They fail, not skip, when the variable is unset (see tests/conftest.py).
"""

from __future__ import annotations

# tenant-unseeded: only tests the transaction-local setting, writes no rows
import os
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from platform_core.db import (
    RolePrivilegeError,
    assert_role_unprivileged,
    create_engine_for_url,
    find_role_violations,
    tenant_transaction,
)
from sqlalchemy import Engine, text

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class _Ctx:
    tenant_id: UUID


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = create_engine_for_url(
        os.environ["ZOGO_TEST_DATABASE_URL"], variable="ZOGO_TEST_DATABASE_URL"
    )
    try:
        yield eng
    finally:
        eng.dispose()


def test_server_is_postgres_15_or_later(engine: Engine) -> None:
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() >= "150000"


def test_setting_is_first_statement_and_visible_in_transaction(engine: Engine) -> None:
    tenant = uuid4()
    with tenant_transaction(engine, _Ctx(tenant)) as session:
        value = session.execute(text("SELECT current_setting('zogo.tenant_id', true)")).scalar_one()
    assert value == str(tenant)


def test_setting_does_not_outlive_transaction_on_reused_connection(engine: Engine) -> None:
    pooled = engine
    tenant_a, tenant_b = uuid4(), uuid4()
    with tenant_transaction(pooled, _Ctx(tenant_a)) as session:
        pid_a = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
    with pooled.connect() as conn:
        leaked = conn.execute(text("SELECT current_setting('zogo.tenant_id', true)")).scalar_one()
        pid_plain = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
    assert leaked in (None, "")
    with tenant_transaction(pooled, _Ctx(tenant_b)) as session:
        seen = session.execute(text("SELECT current_setting('zogo.tenant_id', true)")).scalar_one()
        pid_b = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
    assert seen == str(tenant_b)
    assert pid_a == pid_plain == pid_b  # the pool reused one connection


def test_setting_is_discarded_on_rollback(engine: Engine) -> None:
    with pytest.raises(RuntimeError), tenant_transaction(engine, _Ctx(uuid4())):
        raise RuntimeError("boom")
    with engine.connect() as conn:
        assert conn.execute(
            text("SELECT current_setting('zogo.tenant_id', true)")
        ).scalar_one() in (
            None,
            "",
        )


def test_guard_matches_pg_roles(engine: Engine) -> None:
    with engine.connect() as conn:
        flags = conn.exec_driver_sql(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ).one()
        violations = find_role_violations(conn, schemas=())
        privileged = bool(flags[0] or flags[1])
        assert bool(violations) is privileged
        if privileged:
            with pytest.raises(RolePrivilegeError):
                assert_role_unprivileged(conn, schemas=())
        else:
            assert_role_unprivileged(conn, schemas=())


def test_guard_reports_owned_relation(engine: Engine) -> None:
    schema = f"zogo_guard_{uuid4().hex[:8]}"
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            conn.exec_driver_sql(f'CREATE TABLE "{schema}".t (id int)')
            violations = find_role_violations(conn, schemas=(schema,))
            assert any(f"{schema}.t" in v for v in violations)
            with pytest.raises(RolePrivilegeError):
                assert_role_unprivileged(conn, schemas=(schema,))
        finally:
            trans.rollback()
