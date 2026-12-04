"""Offline: a revision's downgrade drops only the schemas that revision created.

Only ``platform_0001`` creates ``platform``, ``app_cloud`` and ``app_home``. A later downgrade that
dropped one broke every following ``alembic upgrade head`` (``schema "app_home" does not exist``).
Renders ``upgrade R-1:R`` and ``downgrade R:R-1`` for every revision, then ``downgrade base`` and
``upgrade head``. No database and no .env: a dummy URL and ``ZOGO_SKIP_DOTENV=1``.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES

ROOT = Path(__file__).resolve().parents[2]
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"
CHAIN = (
    "platform_0001",
    "platform_0002",
    "mission_engine_0001",
    "mission_engine_0002",
    "cloud_security_0001",
    "home_safety_0001",
    "mission_engine_0003",
    "mission_engine_0004",
    "home_safety_0002",
    "cloud_security_0003",
)
_CREATES = re.compile(r"CREATE SCHEMA(?: IF NOT EXISTS)?\s+(\w+)", re.IGNORECASE)
_DROPS = re.compile(r"DROP SCHEMA(?: IF EXISTS)?\s+(\w+)", re.IGNORECASE)


def _sql(*args: str) -> str:
    env = dict(os.environ)
    env.update(ZOGO_SKIP_DOTENV="1", ZOGO_ENV="test", ZOGO_MIGRATION_DATABASE_URL=DUMMY_URL)
    for variable in ROLE_PASSWORD_VARIABLES.values():
        env.pop(variable, None)
    env.pop("ZOGO_MIGRATION_DROP_ROLES", None)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args, "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, f"alembic {' '.join(args)} failed:\n{done.stderr[-2000:]}"
    return done.stdout


@pytest.mark.parametrize("index", range(len(CHAIN)))
def test_downgrade_drops_only_schemas_its_revision_created(index: int) -> None:
    revision = CHAIN[index]
    previous = CHAIN[index - 1] if index else "base"
    created = set(_CREATES.findall(_sql("upgrade", f"{previous}:{revision}")))
    dropped = set(_DROPS.findall(_sql("downgrade", f"{revision}:{previous}")))
    assert dropped <= created, f"{revision} drops {dropped - created} it did not create"


_NAME = r"[\w.]+"
_CREATE_FUNCTION = re.compile(rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+({_NAME})\s*\(", re.I)
_CREATE_TABLE = re.compile(rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})", re.I)
_CREATE_INDEX = re.compile(
    rf"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})\s+ON\s+({_NAME})", re.I
)
_CREATE_TRIGGER = re.compile(
    rf"CREATE\s+(?:CONSTRAINT\s+)?TRIGGER\s+({_NAME})\b.*?\sON\s+({_NAME})", re.I | re.S
)
_CREATE_POLICY = re.compile(rf"CREATE\s+POLICY\s+({_NAME})\s+ON\s+({_NAME})", re.I)
_CREATE_TYPE = re.compile(rf"CREATE\s+TYPE\s+({_NAME})", re.I)
_CREATE_SEQUENCE = re.compile(rf"CREATE\s+SEQUENCE\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})", re.I)


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _dropped(sql: str, kind: str, name: str) -> bool:
    """True when ``sql`` contains ``DROP <kind> [IF EXISTS] [schema.]name``."""
    short = re.escape(name.split(".")[-1])
    return (
        re.search(rf"DROP\s+{kind}\s+(?:IF\s+EXISTS\s+)?(?:\w+\.)?{short}\b", sql, re.I) is not None
    )


def _dropped_function(sql: str, name: str) -> bool:
    # Dynamic drops (DO blocks that SET ROLE to the owner first) name the function in a literal
    # and run ``DROP FUNCTION %s``; accept that form when the name and the statement both appear.
    if _dropped(sql, "FUNCTION", name):
        return True
    return "DROP FUNCTION" in sql.upper() and name in sql


def _undropped(upgrade_sql: str, downgrade_sql: str) -> list[str]:
    up = _strip_comments(upgrade_sql)
    down = _strip_comments(downgrade_sql)
    restored = {m.lower() for m in _CREATE_FUNCTION.findall(down)}
    missing: list[str] = []
    for name in _CREATE_FUNCTION.findall(up):
        if name.lower() in restored:
            continue  # the downgrade restores the previous definition instead of dropping it
        if not _dropped_function(down, name):
            missing.append(f"function {name}")
    for name in _CREATE_TABLE.findall(up):
        if name.lower() == "zogo_migrations.alembic_version":
            continue  # Alembic's own bookkeeping table, created by the framework, not a revision
        if not _dropped(down, "TABLE", name):
            missing.append(f"table {name}")
    for name in _CREATE_TYPE.findall(up):
        if not _dropped(down, "TYPE", name):
            missing.append(f"type {name}")
    for name in _CREATE_SEQUENCE.findall(up):
        if not _dropped(down, "SEQUENCE", name):
            missing.append(f"sequence {name}")
    for name, table in _CREATE_INDEX.findall(up):
        if not (_dropped(down, "INDEX", name) or _dropped(down, "TABLE", table)):
            missing.append(f"index {name} on {table}")
    for name, table in _CREATE_TRIGGER.findall(up):
        if not (_dropped(down, "TRIGGER", name) or _dropped(down, "TABLE", table)):
            missing.append(f"trigger {name} on {table}")
    for name, table in _CREATE_POLICY.findall(up):
        if not (_dropped(down, "POLICY", name) or _dropped(down, "TABLE", table)):
            missing.append(f"policy {name} on {table}")
    return missing


@pytest.mark.parametrize("index", range(len(CHAIN)))
def test_downgrade_drops_every_object_its_upgrade_created(index: int) -> None:
    revision = CHAIN[index]
    previous = CHAIN[index - 1] if index else "base"
    upgrade_sql = _sql("upgrade", f"{previous}:{revision}")
    downgrade_sql = _sql("downgrade", f"{revision}:{previous}")
    assert not _undropped(upgrade_sql, downgrade_sql), (
        f"{revision} downgrade leaves behind: {_undropped(upgrade_sql, downgrade_sql)}"
    )


def test_leftover_detector_flags_a_missing_function_drop() -> None:
    up = "CREATE OR REPLACE FUNCTION app_cloud.f() RETURNS trigger AS $$ $$; CREATE TABLE s.t (a)"
    assert _undropped(up, "DROP TABLE IF EXISTS s.t") == ["function app_cloud.f"]
    assert _undropped(up, "DROP TABLE s.t; DROP FUNCTION IF EXISTS app_cloud.f()") == []


def test_platform_downgrade_names_leftovers_instead_of_cascading() -> None:
    sql = _sql("downgrade", "platform_0001:base")
    assert "objects remain in ZOGO schemas" in sql
    assert sql.index("objects remain in ZOGO schemas") < sql.index("DROP SCHEMA IF EXISTS")
    assert not re.search(r"DROP\s+SCHEMA[^;]*CASCADE", sql, re.I)


def test_full_downgrade_then_upgrade_renders() -> None:
    assert "DROP SCHEMA" in _sql("downgrade", "head:base")
    assert "CREATE SCHEMA" in _sql("upgrade", "base:head")


def test_provider_revoke_in_mission_engine_0001_names_no_app_schema() -> None:
    sql = _sql("upgrade", "platform_0002:mission_engine_0001")
    block = sql.split("ARRAY['anon', 'authenticated', 'service_role']")[1].split("$zogo$")[0]
    assert "app_home" not in block and "app_cloud" not in block
    assert "pg_namespace WHERE nspname = 'platform'" in block
