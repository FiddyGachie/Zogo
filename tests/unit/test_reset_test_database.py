"""Offline tests for the guards of scripts/reset_test_database.py. No database, no .env."""

from __future__ import annotations

import pytest

from scripts import reset_test_database as reset

GOOD = {
    "ZOGO_ENV": "test",
    "ZOGO_ALLOW_DESTRUCTIVE_TESTS": "1",
    reset.URL_VAR: "postgresql://u:p@localhost:5432/db",
}


def test_all_guards_satisfied_returns_url() -> None:
    assert reset.check_environment_guards(GOOD) == GOOD[reset.URL_VAR]
    assert reset.check_environment_guards({**GOOD, "ZOGO_ENV": "local"}) == GOOD[reset.URL_VAR]


@pytest.mark.parametrize("env", ["", "prod", "production", "staging", "dev"])
def test_refuses_outside_test_or_local(env: str) -> None:
    with pytest.raises(reset.GuardError, match="ZOGO_ENV"):
        reset.check_environment_guards({**GOOD, "ZOGO_ENV": env})


@pytest.mark.parametrize("flag", [None, "", "0", "true", "yes"])
def test_refuses_without_explicit_destructive_flag(flag: str | None) -> None:
    environ = {k: v for k, v in GOOD.items() if k != "ZOGO_ALLOW_DESTRUCTIVE_TESTS"}
    if flag is not None:
        environ["ZOGO_ALLOW_DESTRUCTIVE_TESTS"] = flag
    with pytest.raises(reset.GuardError, match="ZOGO_ALLOW_DESTRUCTIVE_TESTS"):
        reset.check_environment_guards(environ)


def test_refuses_without_database_url_and_never_echoes_it() -> None:
    with pytest.raises(reset.GuardError, match=reset.URL_VAR):
        reset.check_environment_guards({k: v for k, v in GOOD.items() if k != reset.URL_VAR})


def test_tenant_guard_allows_missing_table_and_demo_only() -> None:
    reset.check_tenant_guard(None)
    reset.check_tenant_guard(0)


def test_tenant_guard_refuses_real_tenants() -> None:
    with pytest.raises(reset.GuardError, match="non-demo"):
        reset.check_tenant_guard(1)


def test_only_zogo_schemas_are_dropped() -> None:
    assert reset.ZOGO_SCHEMAS == (
        "platform",
        "app_cloud",
        "app_home",
        "app_status_desk",
        "zogo_migrations",
    )
    statements = reset.drop_statements()
    assert len(statements) == 5
    assert all(
        s.startswith("DROP SCHEMA IF EXISTS ") and s.endswith(" CASCADE") for s in statements
    )
    joined = " ".join(statements).lower()
    for forbidden in ("auth", "storage", "public", "extensions", "role", "pg_"):
        assert f'"{forbidden}"' not in joined
    assert "drop role" not in joined


def test_main_refuses_before_connecting_when_guards_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.setenv("ZOGO_ENV", "production")
    monkeypatch.setenv("ZOGO_ALLOW_DESTRUCTIVE_TESTS", "1")
    monkeypatch.setenv(reset.URL_VAR, "postgresql://secret_user:secret_pw@nowhere.invalid/db")

    def fail(*_: object, **__: object) -> None:
        raise AssertionError("must not create an engine when a guard fails")

    monkeypatch.setattr(reset, "create_engine", fail)
    assert reset.main([]) == 2
    out = capsys.readouterr().out
    assert "ZOGO_ENV" in out
    assert "secret_pw" not in out and "nowhere.invalid" not in out
