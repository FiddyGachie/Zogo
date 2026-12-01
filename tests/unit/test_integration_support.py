"""Offline tests for the integration-suite Alembic helper (dummy URLs, no database)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES
from platform_core.permissions import Role
from platform_core.repositories import MembershipRepository, TenantMismatchError
from platform_core.request_context import RequestContext
from sqlalchemy.orm import Session

from tests.integration_support import (
    REDACTED,
    ROOT,
    RlsOnlyMembershipRepository,
    build_alembic_env,
    format_failure,
    redact,
)

ADMIN = "postgresql://admin:Adm1n-pw@db.example.test:5432/zogo"
OTHER = "postgresql://app:app-pw@db.example.test:5432/zogo"


def test_rls_only_double_bypasses_app_level_tenant_guards() -> None:
    """The RLS test must not silently regress into testing the repository's own check."""
    assert RlsOnlyMembershipRepository._check_tenant is not MembershipRepository._check_tenant
    assert RlsOnlyMembershipRepository._scope is not MembershipRepository._scope
    ctx = RequestContext(
        subject="bob",
        issuer="zogo-local",
        tenant_id=uuid4(),
        tenant_name="Tenant",
        app_id=None,
        role=Role.OWNER,
        correlation_id="corr-test",
    )
    session = Session()  # never used: no statement is executed
    # The real check rejects a foreign tenant; the double must accept it without raising.
    with pytest.raises(TenantMismatchError):
        MembershipRepository(ctx, session)._check_tenant(uuid4())
    RlsOnlyMembershipRepository(ctx, session)._check_tenant(uuid4())


def test_root_is_repository_root() -> None:
    assert (ROOT / "alembic.ini").is_file() or (ROOT / "pyproject.toml").is_file()
    assert ROOT == Path(__file__).resolve().parents[2]


def test_env_sets_migration_url_from_admin_url() -> None:
    base = {
        "ZOGO_MIGRATION_DATABASE_URL": "postgresql://wrong@h/x",
        "ZOGO_ENV": "production",
        "PATH": "p",
    }
    base.update({v: "secret" for v in ROLE_PASSWORD_VARIABLES.values()})
    env = build_alembic_env(base, ADMIN)
    assert env["ZOGO_MIGRATION_DATABASE_URL"] == ADMIN
    assert env["ZOGO_SKIP_DOTENV"] == "1"
    assert env["ZOGO_ENV"] == "test"
    assert env["PATH"] == "p"
    assert not set(ROLE_PASSWORD_VARIABLES.values()) & set(env)
    assert base["ZOGO_ENV"] == "production"  # input not mutated


def test_redact_masks_urls_and_sensitive_values() -> None:
    environ = {
        "ZOGO_TEST_ADMIN_DATABASE_URL": ADMIN,
        "ZOGO_DB_PASSWORD_PLATFORM": "hunter2",
        "ZOGO_ENV": "test",
    }
    text = f"boom {ADMIN} and {OTHER}; password hunter2 env=test"
    out = redact(text, environ)
    assert "Adm1n-pw" not in out
    assert "app-pw" not in out
    assert "hunter2" not in out
    assert "postgresql://" not in out
    assert REDACTED in out
    assert "env=test" in out  # non-sensitive values untouched


def test_failure_message_has_exit_code_and_redacted_output() -> None:
    done = subprocess.CompletedProcess(
        args=[], returncode=3, stdout=f"out {OTHER}", stderr=f"err {ADMIN}"
    )
    msg = format_failure(("upgrade", "head"), done, {"ZOGO_TEST_ADMIN_DATABASE_URL": ADMIN})
    assert "exit code 3" in msg
    assert "alembic upgrade head" in msg
    assert "err " in msg
    assert "out " in msg
    assert "Adm1n-pw" not in msg
    assert "app-pw" not in msg


def test_alembic_env_sets_migration_lock_and_statement_timeouts() -> None:
    env = build_alembic_env({}, ADMIN)
    assert env["ZOGO_MIGRATION_LOCK_TIMEOUT_MS"] == "20000"
    assert env["ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS"] == "300000"


def test_migration_timeout_statements() -> None:
    from platform_core.db.engine import DatabaseConfigError
    from platform_core.db.migrations_support import migration_timeout_statements

    assert migration_timeout_statements({}) == []
    assert migration_timeout_statements(
        {"ZOGO_MIGRATION_LOCK_TIMEOUT_MS": "20000", "ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS": " 5 "}
    ) == ["SET lock_timeout = 20000", "SET statement_timeout = 5"]
    with pytest.raises(DatabaseConfigError):
        migration_timeout_statements({"ZOGO_MIGRATION_LOCK_TIMEOUT_MS": "1; DROP SCHEMA x"})


def test_release_test_connections_disposes_registered_engines() -> None:
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    import tests.integration_support as support
    from tests.integration_support import create_test_engine, release_test_connections

    engine = create_test_engine(ADMIN.replace("postgresql://", "postgresql+psycopg://"))
    try:
        pool_before = engine.pool
        release_test_connections()
        assert engine.pool is not pool_before  # dispose() replaces the pool
    finally:
        # create_test_engine registers a process-wide Engine "connect" listener that runs
        # Postgres SET statements. Remove it so later SQLite-based unit tests are unaffected.
        if event.contains(Engine, "connect", support._apply_server_timeouts):
            event.remove(Engine, "connect", support._apply_server_timeouts)
        support._TIMEOUT_LISTENER_INSTALLED = False
