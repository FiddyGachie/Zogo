"""Unit tests for platform_core.db (task 4.1). No database connection is made."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from platform_core.db import (
    DatabaseConfigError,
    UnknownAppError,
    create_engines,
    create_platform_engine,
    normalize_database_url,
    tenant_transaction,
)

ROOT = Path(__file__).resolve().parents[2]
PLATFORM_URL = "postgresql://zogo_platform:pw-platform@localhost:5432/zogo"


def _environ(*app_ids: str) -> dict[str, str]:
    env = {"ZOGO_DATABASE_URL": PLATFORM_URL}
    for app_id in app_ids:
        env[f"ZOGO_DATABASE_URL_{app_id.upper()}"] = (
            f"postgresql://zogo_app_{app_id}:pw-{app_id}@localhost:5432/zogo"
        )
    return env


def test_normalize_uses_psycopg_driver() -> None:
    assert normalize_database_url(PLATFORM_URL, variable="V").startswith("postgresql+psycopg://")
    assert normalize_database_url("postgres://u:p@h/db", variable="V").startswith(
        "postgresql+psycopg://"
    )


@pytest.mark.parametrize(
    "url",
    ["", "not a url", "mysql://u:p@h/db", "postgresql+psycopg2://u:p@h/db", "postgresql://u:p@h"],
)
def test_normalize_rejects_bad_urls_without_leaking_value(url: str) -> None:
    with pytest.raises(DatabaseConfigError) as info:
        normalize_database_url(url, variable="ZOGO_DATABASE_URL")
    assert "ZOGO_DATABASE_URL" in str(info.value)
    if url:
        assert url not in str(info.value)


def test_platform_engine_requires_variable() -> None:
    with pytest.raises(DatabaseConfigError) as info:
        create_platform_engine({})
    assert info.value.variable == "ZOGO_DATABASE_URL"


def test_each_app_gets_its_own_engine_from_its_own_variable() -> None:
    engines = create_engines(_environ("cloud", "home"), ["cloud", "home"])
    try:
        assert engines.for_app("cloud").url.username == "zogo_app_cloud"
        assert engines.for_app("home").url.username == "zogo_app_home"
        assert engines.platform.url.username == "zogo_platform"
        assert engines.for_app("cloud") is not engines.for_app("home")
    finally:
        engines.dispose()


def test_unknown_app_id_has_no_engine() -> None:
    engines = create_engines(_environ("cloud"), ["cloud"])
    try:
        with pytest.raises(UnknownAppError):
            engines.for_app("home")
    finally:
        engines.dispose()


def test_missing_app_variable_names_it_without_values() -> None:
    with pytest.raises(DatabaseConfigError) as info:
        create_engines(_environ("cloud"), ["cloud", "home"])
    assert info.value.variable == "ZOGO_DATABASE_URL_HOME"
    assert "pw-" not in str(info.value)


def test_third_app_needs_no_code_change() -> None:
    engines = create_engines(_environ("reference_third"), ["reference_third"])
    try:
        assert engines.for_app("reference_third").url.username == "zogo_app_reference_third"
    finally:
        engines.dispose()


@given(st.from_regex(r"[a-z][a-z0-9_]{2,31}", fullmatch=True))
def test_app_engine_variable_is_derived_from_app_id(app_id: str) -> None:
    engines = create_engines(_environ(app_id), [app_id])
    try:
        assert engines.for_app(app_id).url.username == f"zogo_app_{app_id}"
    finally:
        engines.dispose()


@dataclass(frozen=True)
class _Ctx:
    tenant_id: object


def test_tenant_transaction_rejects_non_uuid_before_connecting() -> None:
    engine = create_platform_engine(_environ())
    try:
        with pytest.raises(TypeError), tenant_transaction(engine, _Ctx("not-a-uuid")):  # type: ignore[arg-type]
            pytest.fail("body must not run")
    finally:
        engine.dispose()


# --- static check: no session-level setting of the tenant (Requirement 7.3) -------------------

_FORBIDDEN = (
    re.compile(r"set_config\s*\([^)]*,\s*(false|False|0)\s*\)"),
    re.compile(r"\bSET\s+(SESSION\s+)?zogo\.", re.IGNORECASE),
)
_SOURCE_DIRS = (
    "packages",
    "services",
    "workers",
    "domains",
    *(p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "apps").glob("*/domain"))),
    "migrations",
    "scripts",
)


def find_session_level_settings(source: str) -> list[str]:
    """Return offending lines: session-level SET, set_config(..., false), or a missing flag."""
    hits: list[str] = []
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if _FORBIDDEN[0].search(line) or _FORBIDDEN[1].search(line):
            hits.append(stripped)
    return hits


@pytest.mark.parametrize(
    "bad",
    [
        "conn.execute(text(\"SELECT set_config('zogo.tenant_id', :t, false)\"))",
        "conn.execute(text(\"SET zogo.tenant_id = 'x'\"))",
        "conn.execute(text(\"SET SESSION zogo.tenant_id = 'x'\"))",
    ],
)
def test_static_check_detects_session_level_setting(bad: str) -> None:
    assert find_session_level_settings(bad)


def test_static_check_accepts_transaction_local_form() -> None:
    good = "text(\"SELECT set_config('zogo.tenant_id', :tenant_id, true)\")"
    assert find_session_level_settings(good) == []


def test_repository_has_no_session_level_tenant_setting() -> None:
    offenders: list[str] = []
    for name in _SOURCE_DIRS:
        base = ROOT / name
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if ".venv" in path.parts or "node_modules" in path.parts:
                continue
            for hit in find_session_level_settings(path.read_text(encoding="utf-8")):
                offenders.append(f"{path.relative_to(ROOT)}: {hit}")
    assert offenders == []


def test_default_role_guard_discovers_app_schemas_without_hardcoding_apps() -> None:
    from platform_core.db.guard import find_role_violations

    class Result:
        def __init__(self, rows: list[object]) -> None:
            self.rows = rows

        def one_or_none(self) -> object | None:
            return self.rows[0] if self.rows else None

        def __iter__(self) -> Iterator[object]:
            return iter(self.rows)

    class Connection:
        def __init__(self) -> None:
            self.checked_schemas: list[str] | None = None

        def execute(self, statement: object, parameters: dict[str, object] | None = None) -> Result:
            sql = str(statement)
            if "pg_class" in sql:
                assert parameters is not None
                self.checked_schemas = parameters["schemas"]  # type: ignore[assignment]
                return Result([])
            if "SELECT nspname" in sql:
                return Result(
                    [SimpleNamespace(nspname="app_cloud"), SimpleNamespace(nspname="app_home")]
                )
            if "pg_roles" in sql:
                return Result([SimpleNamespace(rolsuper=False, rolbypassrls=False)])
            raise AssertionError(f"unexpected query: {sql}")

    connection = Connection()
    assert find_role_violations(connection) == []  # type: ignore[arg-type]
    assert connection.checked_schemas == ["platform", "app_cloud", "app_home"]
