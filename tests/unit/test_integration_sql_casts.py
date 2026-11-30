"""Offline guard: integration-test SQL must not `||`-concatenate non-text catalog columns.

On PostgreSQL 17, ``text || "char"`` raises AmbiguousFunction and ``text || boolean`` is easy to
get wrong, so such columns need ``::text`` (or ``format()``). This scans the SQL in
tests/integration/*.py; it makes no database connection.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

INTEGRATION_DIR = Path(__file__).resolve().parents[1] / "integration"

# "char", boolean and similar catalog columns that must be cast before concatenation.
NON_TEXT_COLUMNS = (
    "relkind",
    "relpersistence",
    "relreplident",
    "relrowsecurity",
    "relforcerowsecurity",
    "relispartition",
    "prokind",
    "provolatile",
    "proparallel",
    "prosecdef",
    "proleakproof",
    "defaclobjtype",
    "attidentity",
    "attgenerated",
    "attnotnull",
    "contype",
    "confupdtype",
    "confdeltype",
    "polcmd",
    "polpermissive",
    "rolsuper",
    "rolinherit",
    "rolcreaterole",
    "rolcreatedb",
    "rolcanlogin",
    "rolreplication",
    "rolbypassrls",
    "relacl",
    "nspacl",
    "proacl",
    "attacl",
    "defaclacl",
)
_COLUMN = r"(?:\w+\.)?(?:" + "|".join(NON_TEXT_COLUMNS) + r")\b(?!\s*::)"
UNCAST = re.compile(rf"\|\|\s*{_COLUMN}|{_COLUMN}\s*\|\|")


def _join_literals(source: str) -> str:
    """Merge adjacent string literals, so SQL split over lines is seen whole."""
    return re.sub(r"[\"']\s*\n\s*[fr]?[\"']", "", source)


def _joined_source(path: Path) -> str:
    return _join_literals(path.read_text(encoding="utf-8"))


def find_uncast_concatenations(source: str) -> list[str]:
    return [m.group(0) for m in UNCAST.finditer(source)]


def test_detector_flags_uncast_and_accepts_cast() -> None:
    assert find_uncast_concatenations("SELECT 'k=' || c.relkind FROM pg_class c")
    assert find_uncast_concatenations("SELECT rolsuper || ' x' FROM pg_roles")
    assert not find_uncast_concatenations("SELECT 'k=' || c.relkind::text FROM pg_class c")
    assert not find_uncast_concatenations("SELECT format('%s', c.relkind) FROM pg_class c")
    split = '"SELECT n.nspname || \'k=\' || "\n"c.relkind FROM pg_class c"'
    assert find_uncast_concatenations(_join_literals(split))


@pytest.mark.parametrize("path", sorted(INTEGRATION_DIR.glob("*.py")), ids=lambda p: p.name)
def test_integration_sql_has_no_uncast_catalog_concatenation(path: Path) -> None:
    offenders = find_uncast_concatenations(_joined_source(path))
    assert not offenders, f"{path.name}: cast with ::text or use format(): {offenders}"
