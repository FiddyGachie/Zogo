"""Offline: every raw ``INSERT INTO platform.<table>`` in tests/ names each required column.

A seed that omits a NOT NULL column without a default fails only against a real database, after
the user has already run the suite. This test renders the migration chain as SQL
(``alembic upgrade head --sql``, dummy URL, ``ZOGO_SKIP_DOTENV=1``, no database and no .env),
reads the NOT NULL no-default columns of each ``platform`` table, then parses every string literal
under tests/ that holds ``INSERT INTO platform.<table> (...)`` and compares the column lists. It
also checks that no seed uses a bind-looking ``:digits`` fragment and that the mission seed in
``tests/integration_support.py`` uses a ``state_reason`` the CHECK of ``mission_engine_0004``
accepts.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"

_CREATE_TABLE = re.compile(r"CREATE TABLE platform\.(\w+) \((.*?)\n\)", re.DOTALL)
_INSERT = re.compile(r"INSERT\s+INTO\s+platform\.(\w+)\s*\(([^)]*)\)", re.IGNORECASE)
# What SQLAlchemy ``text()`` reads as a bind parameter but a person reads as a literal: ``:30``.
_DIGIT_BIND = re.compile(r"(?<![:\w\\]):\d")
_NOT_CONSTRAINT = ("CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN")


def required_columns(sql: str) -> dict[str, set[str]]:
    """Map each ``platform`` table to its NOT NULL columns that have no DEFAULT."""
    tables: dict[str, set[str]] = {}
    for table, body in _CREATE_TABLE.findall(sql):
        required: set[str] = set()
        for raw in body.split("\n"):
            line = raw.strip().rstrip(",").strip()
            if not line or line.startswith(_NOT_CONSTRAINT):
                continue
            name = line.split()[0]
            if "NOT NULL" in line and "DEFAULT" not in line:
                required.add(name)
        tables[table] = required
    return tables


def raw_inserts(source: str) -> Iterator[tuple[int, str, set[str], str]]:
    """Yield (line, table, columns, literal) for each INSERT into a platform table."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            literal = node.value
        elif isinstance(node, ast.JoinedStr):
            literal = "".join(
                part.value
                for part in node.values
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            )
        else:
            continue
        for match in _INSERT.finditer(literal):
            columns = {c.strip() for c in match.group(2).split(",") if c.strip()}
            yield node.lineno, match.group(1), columns, literal


@pytest.fixture(scope="module")
def migration_sql() -> str:
    env = dict(os.environ)
    env.update(ZOGO_SKIP_DOTENV="1", ZOGO_ENV="test", ZOGO_MIGRATION_DATABASE_URL=DUMMY_URL)
    for variable in ROLE_PASSWORD_VARIABLES.values():
        env.pop(variable, None)
    env.pop("ZOGO_MIGRATION_DROP_ROLES", None)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def _seed_files() -> list[Path]:
    return sorted(p for p in TESTS.rglob("*.py") if p != Path(__file__).resolve())


def test_required_columns_parser_reads_the_rendered_mission_table(migration_sql: str) -> None:
    tables = required_columns(migration_sql)
    assert {
        "mission_id",
        "tenant_id",
        "app_id",
        "mission_type",
        "objective",
        "state",
        "state_reason",
        "actor_issuer",
        "actor_subject",
        "correlation_id",
        "idempotency_key",
        "request_hash",
        "deadline_at",
    } <= tables["mission"]
    assert not {"version", "created_at", "terminal_hook_failures"} & tables["mission"]


def test_every_mission_insert_in_tests_sets_every_required_column(migration_sql: str) -> None:
    required = required_columns(migration_sql)["mission"]
    checked = 0
    problems: list[str] = []
    for path in _seed_files():
        for line, table, columns, _ in raw_inserts(path.read_text(encoding="utf-8")):
            if table != "mission":
                continue
            checked += 1
            missing = sorted(required - columns)
            if missing:
                problems.append(f"{path.relative_to(ROOT)}:{line} lacks {missing}")
    assert checked > 0, "no INSERT INTO platform.mission found: the scan is broken"
    assert problems == []


def test_every_platform_insert_in_tests_sets_its_required_columns(migration_sql: str) -> None:
    tables = required_columns(migration_sql)
    problems: list[str] = []
    for path in _seed_files():
        for line, table, columns, _ in raw_inserts(path.read_text(encoding="utf-8")):
            if table not in tables:
                continue
            missing = sorted(tables[table] - columns)
            if missing:
                problems.append(f"{path.relative_to(ROOT)}:{line} {table} lacks {missing}")
    assert problems == []


def test_no_insert_literal_contains_a_digit_bind_lookalike() -> None:
    problems: list[str] = []
    for path in _seed_files():
        for line, _, _, literal in raw_inserts(path.read_text(encoding="utf-8")):
            if _DIGIT_BIND.search(literal):
                problems.append(f"{path.relative_to(ROOT)}:{line}")
    assert problems == []


def test_missing_column_is_detected() -> None:
    source = 'SQL = "INSERT INTO platform.mission (mission_id, tenant_id) VALUES (:m, :t)"'
    found = list(raw_inserts(source))
    assert [(table, cols) for _, table, cols, _ in found] == [
        ("mission", {"mission_id", "tenant_id"})
    ]
    sql = "CREATE TABLE platform.mission (\n\tmission_id UUID NOT NULL, \n\tnote TEXT, \n"
    sql += "\tversion INTEGER DEFAULT 1 NOT NULL, \n\tPRIMARY KEY (mission_id)\n)"
    assert required_columns(sql) == {"mission": {"mission_id"}}


def test_shared_seed_uses_a_reason_the_state_reason_check_accepts() -> None:
    import importlib.util

    from tests import integration_support

    path = ROOT / "skeleton" / "migrations" / "versions" / "mission_engine_0004.py"
    spec = importlib.util.spec_from_file_location("mission_engine_0004", path)
    assert spec is not None and spec.loader is not None
    revision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(revision)

    assert "state_reason" in integration_support.MISSION_INSERT_SQL
    assert "none" in revision.STATE_REASONS  # the default of seed_mission
    assert {"terminal_hook_failed", "unresolved_action", "succeeded"} <= set(revision.STATE_REASONS)
