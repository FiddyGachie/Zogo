"""``/health``, ``/ready`` and OpenAPI gating (task 13.1). No database: probes are fakes."""

from __future__ import annotations

import asyncio
import io
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.db.readiness import (
    DatabaseReadiness,
    SqlReadinessProbe,
    head_provider_for,
    script_directory_head,
)
from platform_core.registry import AppLoadResult, LoadFailure
from zogo_api.main import create_app
from zogo_api.readiness import MIGRATIONS_DIR, evaluate_readiness
from zogo_api.settings import Settings, load_settings

ROOT = Path(__file__).resolve().parents[2]
CANARY = "canary-secret-value-9f8e7d6c"
URL_CANARY = f"postgresql://user:{CANARY}@db-host.internal:5432/zogo"


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject="alice", issuer="zogo-local")


def settings_for(env: str) -> Settings:
    local = env in {"local", "test"}
    return load_settings(
        {
            "ZOGO_ENV": env,
            "ZOGO_AUTH_MODE": "local_test" if local else "oidc",
            "ZOGO_OIDC_ISSUER": "https://issuer.example.com",
            "ZOGO_OIDC_AUDIENCE": "zogo",
            "ZOGO_DATABASE_URL": URL_CANARY,
            "ZOGO_STORAGE_SECRET_KEY_CLOUD": CANARY,
        }
    )


class CountingProbe:
    def __init__(self, result: DatabaseReadiness | Exception) -> None:
        self.result = result
        self.calls = 0

    def __call__(self) -> DatabaseReadiness:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


OK = DatabaseReadiness(database=True, migrations=True)
FAILED_APP = AppLoadResult((), (LoadFailure("dist", "ep", (f"bad {CANARY}",)),))


def client_for(
    probe: CountingProbe, *, env: str = "test", load_result: AppLoadResult | None = None
) -> TestClient:
    app = create_app(
        settings_for(env),
        auth_adapter=FakeAuth(),
        readiness_probe=probe,
        load_result=load_result,
    )
    return TestClient(app, raise_server_exceptions=False)


def test_health_is_ok_without_auth_and_without_probe() -> None:
    probe = CountingProbe(OK)
    response = client_for(probe).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert probe.calls == 0


def test_ready_ok() -> None:
    response = client_for(CountingProbe(OK)).get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "migrations": "ok", "apps": "ok"},
    }


@pytest.mark.parametrize(
    ("result", "load_result", "expected"),
    [
        (
            DatabaseReadiness(database=False, migrations=False),
            None,
            {"database": "fail", "migrations": "fail", "apps": "ok"},
        ),
        (
            DatabaseReadiness(database=True, migrations=False),
            None,
            {"database": "ok", "migrations": "fail", "apps": "ok"},
        ),
        (OK, FAILED_APP, {"database": "ok", "migrations": "ok", "apps": "fail"}),
        (
            RuntimeError(f"connect to {URL_CANARY} failed"),
            None,
            {"database": "fail", "migrations": "fail", "apps": "ok"},
        ),
    ],
)
def test_ready_not_ready_has_only_fixed_keys_and_no_canary(
    result: DatabaseReadiness | Exception,
    load_result: AppLoadResult | None,
    expected: dict[str, str],
) -> None:
    response = client_for(CountingProbe(result), load_result=load_result).get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": expected}
    assert CANARY not in response.text
    assert "db-host.internal" not in response.text
    for name, value in response.headers.items():
        assert CANARY not in name + value


def test_ready_timeout_reports_database_fail() -> None:
    def slow() -> DatabaseReadiness:
        time.sleep(0.5)
        return OK

    report = asyncio.run(evaluate_readiness(slow, AppLoadResult((), ()), timeout_seconds=0.05))
    assert (report.database, report.migrations, report.apps) == (False, False, True)
    assert not report.ready


def test_probe_without_engine_reports_fail() -> None:
    probe = SqlReadinessProbe(None, head_provider_for(MIGRATIONS_DIR))
    assert probe() == DatabaseReadiness(database=False, migrations=False)


def test_script_directory_head_is_the_single_revision() -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1
    assert script_directory_head(MIGRATIONS_DIR) == heads[0]


def test_head_provider_for_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(Exception):  # noqa: B017 - any alembic/OS error means "cannot verify"
        head_provider_for(tmp_path / "missing")()


@pytest.mark.parametrize("env", ["local", "test"])
def test_openapi_served_in_local_and_test(env: str) -> None:
    response = client_for(CountingProbe(OK), env=env).get("/api/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/v1/health" in response.json()["paths"]
    assert "/api/v1/ready" in response.json()["paths"]


@pytest.mark.parametrize("env", ["production", "staging"])
def test_openapi_not_served_in_production_or_staging(env: str) -> None:
    response = client_for(CountingProbe(OK), env=env).get("/api/v1/openapi.json")
    assert response.status_code == 404


def _migration_sql(direction: str) -> str:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "skeleton" / "migrations"))
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    if direction == "up":
        command.upgrade(cfg, "platform_0001:platform_0002", sql=True)
    else:
        command.downgrade(cfg, "platform_0002:platform_0001", sql=True)
    return buffer.getvalue()


def test_readiness_grant_migration_is_minimal_and_reversible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.setenv("ZOGO_MIGRATION_DATABASE_URL", "postgresql://u:p@localhost:5432/dummy")
    up = _migration_sql("up")
    assert "GRANT USAGE ON SCHEMA zogo_migrations TO zogo_platform" in up
    assert "GRANT SELECT (version_num) ON zogo_migrations.alembic_version TO zogo_platform" in up
    assert "ALTER ROLE" not in up
    down = _migration_sql("down")
    assert "REVOKE SELECT (version_num) ON zogo_migrations.alembic_version" in down
    assert "REVOKE USAGE ON SCHEMA zogo_migrations FROM zogo_platform" in down
