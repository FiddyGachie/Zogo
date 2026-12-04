"""Offline checks of the every-run role password sync. No database connection is made."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from platform_core.db.migrations_support import (
    ROLE_PASSWORD_VARIABLES,
    STATUS_DESK_PASSWORD_VARIABLES,
    STATUS_DESK_ROLE,
    apply_role_passwords,
    read_status_desk_passwords,
    sync_role_passwords,
)

ROOT = Path(__file__).resolve().parents[2]
CANARY = "CANARY-SYNC-Pw-4Qz!x"
ROOT_ROLES = tuple(ROLE_PASSWORD_VARIABLES)
SD_ROLES = tuple(STATUS_DESK_PASSWORD_VARIABLES)
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"


class _FakeConnection:
    """Records statements and bound values; answers the pg_roles lookup from ``existing``."""

    def __init__(self, existing: set[str]) -> None:
        self.existing = existing
        self.statements: list[str] = []
        self.params: list[dict[str, Any]] = []

    def execute(self, clause: Any, params: dict[str, Any] | None = None) -> list[tuple[str]]:
        sql = str(clause)
        self.statements.append(sql)
        self.params.append(params or {})
        if "pg_roles" in sql:
            names = (params or {})["names"]
            return [(n,) for n in names if n in self.existing]
        return []

    @property
    def altered(self) -> list[str]:
        return [s for s in self.statements if "ALTER ROLE" in s]


def test_only_non_empty_passwords_for_existing_roles_are_applied() -> None:
    conn = _FakeConnection(existing={"zogo_platform", "zogo_app_home"})
    passwords = {
        "zogo_platform": "a",
        "zogo_app_cloud": "b",  # role absent
        "zogo_app_home": "   ",  # blank
    }
    applied = sync_role_passwords(conn, passwords, allowed_roles=ROOT_ROLES)  # type: ignore[arg-type]
    assert applied == ["zogo_platform"]
    assert len(conn.altered) == 1
    assert "'zogo_platform'" in conn.altered[0]


def test_nothing_is_applied_when_no_role_exists_or_no_password() -> None:
    conn = _FakeConnection(existing=set())
    assert sync_role_passwords(conn, {"zogo_platform": "a"}, allowed_roles=ROOT_ROLES) == []  # type: ignore[arg-type]
    assert conn.altered == []
    conn = _FakeConnection(existing={"zogo_platform"})
    assert sync_role_passwords(conn, {}, allowed_roles=ROOT_ROLES) == []  # type: ignore[arg-type]
    assert conn.statements == []


@pytest.mark.parametrize("blank", ["", "  ", "\t"])
def test_apply_refuses_blank_password_without_leaking(blank: str) -> None:
    conn = _FakeConnection(existing={"zogo_platform"})
    with pytest.raises(ValueError, match="empty password") as caught:
        apply_role_passwords(conn, {"zogo_platform": blank})  # type: ignore[arg-type]
    assert conn.statements == []
    assert repr(blank) not in str(caught.value) or blank == ""


def test_unknown_role_is_refused() -> None:
    conn = _FakeConnection(existing={"postgres"})
    with pytest.raises(ValueError, match="unknown application role"):
        sync_role_passwords(conn, {"postgres": CANARY}, allowed_roles=ROOT_ROLES)  # type: ignore[arg-type]
    assert conn.statements == []


def test_password_is_bound_never_in_sql_text_and_only_login_is_altered() -> None:
    conn = _FakeConnection(existing={"zogo_platform"})
    sync_role_passwords(conn, {"zogo_platform": CANARY}, allowed_roles=ROOT_ROLES)  # type: ignore[arg-type]
    assert all(CANARY not in s for s in conn.statements)
    assert any(p.get("value") == CANARY for p in conn.params)
    assert "set_config" in conn.statements[-1]  # setting cleared afterwards
    assert all(p.get("value") != CANARY for p in conn.params[-1:])
    alter = conn.altered[0]
    assert "LOGIN PASSWORD" in alter
    for forbidden in ("SUPERUSER", "BYPASSRLS", "CREATEDB", "CREATEROLE", "REPLICATION"):
        assert forbidden not in alter


def test_status_desk_selects_only_its_role_and_non_blank_value() -> None:
    assert read_status_desk_passwords({"ZOGO_DB_PASSWORD_STATUS_DESK": "  "}) == {}
    assert read_status_desk_passwords({}) == {}
    env = {"ZOGO_DB_PASSWORD_STATUS_DESK": "x", "ZOGO_DB_PASSWORD_CLOUD": "y"}
    assert read_status_desk_passwords(env) == {STATUS_DESK_ROLE: "x"}


def test_status_desk_sync_applies_when_role_exists_and_skips_otherwise() -> None:
    conn = _FakeConnection(existing={STATUS_DESK_ROLE})
    passwords = read_status_desk_passwords({"ZOGO_DB_PASSWORD_STATUS_DESK": CANARY})
    assert sync_role_passwords(conn, passwords, allowed_roles=SD_ROLES) == [STATUS_DESK_ROLE]  # type: ignore[arg-type]
    assert all(CANARY not in s for s in conn.statements)
    absent = _FakeConnection(existing=set())
    assert sync_role_passwords(absent, passwords, allowed_roles=SD_ROLES) == []  # type: ignore[arg-type]
    assert absent.altered == []
    with pytest.raises(ValueError, match="unknown application role"):
        sync_role_passwords(conn, {"zogo_platform": CANARY}, allowed_roles=SD_ROLES)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("ini", "argv"),
    [
        ("alembic.ini", ["upgrade", "head"]),
        ("apps/status-desk/domain/alembic.ini", ["upgrade", "head"]),
    ],
)
def test_offline_sql_emits_no_password(ini: str, argv: list[str]) -> None:
    env = dict(os.environ)
    env.update(
        {
            "ZOGO_ENV": "test",
            "ZOGO_MIGRATION_DATABASE_URL": DUMMY_URL,
            "ZOGO_MIGRATION_LOCK_TIMEOUT_MS": "",
            "ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS": "",
        }
    )
    for variable in (*ROLE_PASSWORD_VARIABLES.values(), *STATUS_DESK_PASSWORD_VARIABLES.values()):
        env[variable] = CANARY
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "-c", ini, *argv, "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-1500:]
    assert CANARY not in done.stdout
    assert CANARY not in done.stderr
