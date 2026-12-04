"""Offline unit tests for the seed script and the Tenant_Factory (task 4.3). No database."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
import zogo.scripts.seed as seed_script
from platform_core.seed import constants
from platform_core.seed.runner import (
    SeedRefusedError,
    check_environment,
    seed_database,
)
from platform_core.tenants import create_tenant


class _Result:
    def __init__(self, row: object | None) -> None:
        self._row = row

    def first(self) -> object | None:
        return self._row


class _RecordingConnection:
    """Records executed SQL and parameters. Pretends every insert created a row."""

    def __init__(self, existing: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._existing = existing

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        self.calls.append((str(statement), dict(params or {})))
        return _Result(None if self._existing else (1,))


class _ExplodingEngine:
    """Any use means the seed touched the database."""

    def begin(self) -> Any:
        raise AssertionError("database was opened")

    def connect(self) -> Any:
        raise AssertionError("database was opened")


def test_constants_match_requirement_14_6() -> None:
    assert constants.LOCAL_ISSUER == "zogo-local"
    assert [t.name for t in constants.TENANTS] == ["tenant_alpha", "tenant_beta"]
    roles = {(m.subject, m.tenant_id, m.role) for m in constants.MEMBERSHIPS}
    alpha, beta = constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID
    assert roles == {
        ("alice", alpha, "owner"),
        ("bob", alpha, "member"),
        ("carol", beta, "owner"),
        ("dave", alpha, "member"),
        ("dave", beta, "member"),
    }
    installed = {(i.tenant_id, i.app_id) for i in constants.INSTALLATIONS}
    # Status Desk is installed for tenant_alpha only (tenant_beta is the not-installed case).
    assert installed == {(t, a) for t in (alpha, beta) for a in ("cloud", "home")} | {
        (alpha, "status_desk")
    }


def test_fixed_uuids_are_unique_and_valid() -> None:
    ids = (
        [t.id for t in constants.TENANTS]
        + [m.id for m in constants.MEMBERSHIPS]
        + [i.id for i in constants.INSTALLATIONS]
    )
    assert len(ids) == len(set(ids))
    assert all(isinstance(i, UUID) for i in ids)


@pytest.mark.parametrize("value", ["staging", "production", "", "prod", "LOCAL"])
def test_environment_refused(value: str) -> None:
    with pytest.raises(SeedRefusedError):
        check_environment({"ZOGO_ENV": value})


def test_environment_unset_is_refused() -> None:
    with pytest.raises(SeedRefusedError):
        check_environment({})


@pytest.mark.parametrize("value", ["local", "test"])
def test_environment_allowed(value: str) -> None:
    assert check_environment({"ZOGO_ENV": value}) == value


@pytest.mark.parametrize("value", ["staging", "production"])
def test_refused_environment_opens_no_connection(value: str) -> None:
    with pytest.raises(SeedRefusedError):
        seed_database(_ExplodingEngine(), {"ZOGO_ENV": value})  # type: ignore[arg-type]


def test_main_exit_codes_without_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert seed_script.main({"ZOGO_ENV": "production"}) == seed_script.EXIT_REFUSED
    assert seed_script.main({"ZOGO_ENV": "staging"}) == seed_script.EXIT_REFUSED
    assert seed_script.main({"ZOGO_ENV": "test"}) == seed_script.EXIT_CONFIG
    err = capsys.readouterr().err
    assert "ZOGO_MIGRATION_DATABASE_URL" in err


def test_main_invalid_url_is_config_error_without_leaking(
    capsys: pytest.CaptureFixture[str],
) -> None:
    url = "mysql://user:s3cretpw@host/db"
    code = seed_script.main({"ZOGO_ENV": "test", "ZOGO_MIGRATION_DATABASE_URL": url})
    out = capsys.readouterr()
    assert code == seed_script.EXIT_CONFIG
    assert "s3cretpw" not in out.out + out.err


def test_factory_defaults_is_demo_false_and_scopes_tenant_first() -> None:
    conn = _RecordingConnection()
    tenant_id = uuid4()
    assert create_tenant(conn, tenant_id, "acme") is True  # type: ignore[arg-type]
    scope_sql, scope_params = conn.calls[0]
    assert "set_config" in scope_sql and scope_params == {"tenant_id": str(tenant_id)}
    assert ", true)" in scope_sql
    insert_sql, params = conn.calls[1]
    assert "ON CONFLICT (id) DO NOTHING" in insert_sql
    assert params == {"id": tenant_id, "name": "acme", "is_demo": False}


def test_factory_reports_existing_tenant_as_not_created() -> None:
    conn = _RecordingConnection(existing=True)
    assert create_tenant(conn, uuid4(), "acme", is_demo=True) is False  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["", "x" * 201])
def test_factory_rejects_bad_name_before_any_sql(name: str) -> None:
    conn = _RecordingConnection()
    with pytest.raises(ValueError):
        create_tenant(conn, uuid4(), name)  # type: ignore[arg-type]
    assert conn.calls == []


def test_factory_rejects_non_uuid() -> None:
    with pytest.raises(TypeError):
        create_tenant(_RecordingConnection(), "not-a-uuid", "acme")  # type: ignore[arg-type]
