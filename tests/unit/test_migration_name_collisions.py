"""Offline check: no constraint or index name equals a table name (all migration revisions).

In PostgreSQL tables and indexes share one relation namespace per schema, and a UNIQUE or PRIMARY
KEY constraint creates an index of the constraint's name. A constraint named like a table of the
same schema fails the upgrade with 42P07. The check renders the whole upgrade chain as SQL
(``alembic upgrade head --sql``, no database connection) so names built in loops and f-strings
are covered, then compares every CREATE TABLE name with every index and constraint name.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES

ROOT = Path(__file__).resolve().parents[2]

_NAME = r'"?([A-Za-z_][A-Za-z0-9_]*)"?'
_QUALIFIER = r'(?:"?[A-Za-z_][A-Za-z0-9_]*"?\.)?'
_TABLE_RE = re.compile(rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?{_QUALIFIER}{_NAME}", re.I)
_INDEX_RE = re.compile(
    rf"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?{_NAME}\s+ON\b",
    re.I,
)
_CONSTRAINT_RE = re.compile(rf"\bCONSTRAINT\s+{_NAME}", re.I)


def relation_name_collisions(sql: str) -> dict[str, list[str]]:
    """Map each table name that is also an index or constraint name to the kinds that reuse it."""
    tables = {match.group(1).lower() for match in _TABLE_RE.finditer(sql)}
    reused: dict[str, list[str]] = {}
    for kind, pattern in (("index", _INDEX_RE), ("constraint", _CONSTRAINT_RE)):
        for match in pattern.finditer(sql):
            name = match.group(1).lower()
            if name in tables:
                reused.setdefault(name, []).append(kind)
    return reused


def _upgrade_sql(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.setenv("ZOGO_MIGRATION_DATABASE_URL", "postgresql://u:p@localhost:5432/dummy")
    for variable in ROLE_PASSWORD_VARIABLES.values():
        monkeypatch.setenv(variable, "offline-placeholder-secret")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "skeleton" / "migrations"))
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    return buffer.getvalue()


def test_checker_flags_a_unique_constraint_named_like_its_sibling_table() -> None:
    sql = (
        "CREATE TABLE platform.mission_idempotency (id uuid);\n"
        "CREATE TABLE platform.mission (id uuid, "
        "CONSTRAINT mission_idempotency UNIQUE (id));\n"
        "CREATE UNIQUE INDEX mission_idempotency ON platform.mission (id);\n"
    )
    assert relation_name_collisions(sql) == {"mission_idempotency": ["index", "constraint"]}


def test_checker_accepts_distinct_names() -> None:
    sql = (
        "CREATE TABLE platform.mission_idempotency (id uuid);\n"
        "CREATE TABLE platform.mission (id uuid, "
        "CONSTRAINT mission_idempotency_key_uq UNIQUE (id));\n"
    )
    assert relation_name_collisions(sql) == {}


def test_no_constraint_or_index_name_equals_a_table_name(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = _upgrade_sql(monkeypatch)
    assert "CREATE TABLE" in sql  # the scan saw the real chain, not an empty render
    assert relation_name_collisions(sql) == {}


def test_mission_idempotency_constraint_is_renamed(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = _upgrade_sql(monkeypatch)
    assert (
        "CONSTRAINT mission_idempotency_key_uq UNIQUE (tenant_id, app_id, idempotency_key)" in sql
    )
