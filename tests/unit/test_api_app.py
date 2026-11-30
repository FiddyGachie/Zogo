"""App factory, correlation middleware, Error_Envelope and startup guards (task 7.1).

No database: the app gets a fake auth adapter and no engines.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Iterator

import pytest
from fastapi import APIRouter, BackgroundTasks, Query
from fastapi.testclient import TestClient
from platform_core.auth import AuthFailure, Identity
from zogo_api.errors import ERROR_STATUS, ApiError, ErrorEnvelope
from zogo_api.main import API_PREFIX, create_api_router, create_app, create_app_from_env
from zogo_api.settings import Settings, load_settings
from zogo_observability import JsonFormatter, get_correlation_id

CANARY = "canary-secret-value-9f8e7d6c"
BASE_ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}


class FakeAuth:
    def __init__(self, failure: AuthFailure | None = None) -> None:
        self._failure = failure

    async def authenticate(self, bearer_token: str) -> Identity:
        if self._failure is not None:
            raise self._failure
        return Identity(subject="alice", issuer="zogo-local")


def make_settings() -> Settings:
    return load_settings(BASE_ENV)


def make_client(*, started: list[str] | None = None) -> TestClient:
    hooks = [lambda: started.append("hook")] if started is not None else []
    app = create_app(make_settings(), auth_adapter=FakeAuth(), startup_hooks=hooks)
    router: APIRouter = create_api_router()
    background_seen: list[str] = []

    @router.get("/ping")
    async def ping() -> dict[str, str]:
        return {"correlation_id": get_correlation_id()}

    @router.get("/items")
    async def items(limit: int = Query(...)) -> dict[str, int]:
        return {"limit": limit}

    @router.get("/auth-fail")
    async def auth_fail() -> None:
        raise AuthFailure("unauthenticated")

    @router.get("/auth-down")
    async def auth_down() -> None:
        raise AuthFailure("provider_unavailable")

    @router.get("/domain")
    async def domain() -> None:
        raise ApiError("duplicate_app_id", "App already registered")

    @router.get("/boom")
    async def boom() -> None:
        raise RuntimeError(f"failure with {CANARY}")

    @router.get("/background")
    async def background(tasks: BackgroundTasks) -> dict[str, str]:
        tasks.add_task(lambda: background_seen.append(get_correlation_id()))
        return {"correlation_id": get_correlation_id()}

    @router.get("/background-seen")
    async def background_seen_route() -> dict[str, list[str]]:
        return {"seen": background_seen}

    app.include_router(router)
    return TestClient(app)


def parse_envelope(response_json: object) -> ErrorEnvelope:
    return ErrorEnvelope.model_validate(response_json)


def test_valid_correlation_id_is_echoed_and_bound() -> None:
    client = make_client()
    response = client.get(f"{API_PREFIX}/ping", headers={"X-Correlation-ID": "req-1234.ab_C"})
    assert response.headers["X-Correlation-ID"] == "req-1234.ab_C"
    assert response.json() == {"correlation_id": "req-1234.ab_C"}


@pytest.mark.parametrize(
    "bad", ["short", "x" * 65, "has space here", "semi;colon;id", "a/b/c/d/e/f"]
)
def test_invalid_correlation_id_is_replaced_by_uuid4(bad: str) -> None:
    client = make_client()
    response = client.get(f"{API_PREFIX}/ping", headers={"X-Correlation-ID": bad})
    returned = response.headers["X-Correlation-ID"]
    assert returned != bad
    assert uuid.UUID(returned).version == 4


def test_missing_correlation_id_is_generated() -> None:
    response = make_client().get(f"{API_PREFIX}/ping")
    assert uuid.UUID(response.headers["X-Correlation-ID"]).version == 4


def test_correlation_id_reaches_background_tasks() -> None:
    client = make_client()
    client.get(f"{API_PREFIX}/background", headers={"X-Correlation-ID": "bg-correlation-1"})
    assert client.get(f"{API_PREFIX}/background-seen").json() == {"seen": ["bg-correlation-1"]}


def test_unknown_route_is_a_404_envelope_with_header() -> None:
    response = make_client().get("/nope", headers={"X-Correlation-ID": "corr-id-0001"})
    envelope = parse_envelope(response.json())
    assert response.status_code == 404
    assert envelope.error.code == "not_found"
    assert envelope.error.correlation_id == "corr-id-0001"
    assert response.headers["X-Correlation-ID"] == "corr-id-0001"


def test_method_not_allowed_is_an_envelope() -> None:
    response = make_client().post(f"{API_PREFIX}/ping")
    assert response.status_code == 405
    assert parse_envelope(response.json()).error.code == "method_not_allowed"


def test_validation_details_hold_only_loc_and_msg() -> None:
    response = make_client().get(f"{API_PREFIX}/items", params={"limit": CANARY})
    envelope = parse_envelope(response.json())
    assert response.status_code == 422
    assert envelope.error.code == "validation_error"
    assert envelope.error.details
    for detail in envelope.error.details:
        assert set(detail) == {"loc", "msg"}
    assert CANARY not in response.text


def test_auth_failures_reveal_nothing() -> None:
    client = make_client()
    unauth = client.get(f"{API_PREFIX}/auth-fail", headers={"Authorization": f"Bearer {CANARY}"})
    assert unauth.status_code == 401
    assert unauth.headers["WWW-Authenticate"] == "Bearer"
    assert parse_envelope(unauth.json()).error.code == "unauthenticated"
    assert CANARY not in unauth.text

    down = client.get(f"{API_PREFIX}/auth-down")
    assert down.status_code == 503
    assert parse_envelope(down.json()).error.code == "auth_provider_unavailable"


def test_domain_error_maps_through_the_code_table() -> None:
    response = make_client().get(f"{API_PREFIX}/domain")
    assert response.status_code == 409
    assert parse_envelope(response.json()).error.code == "duplicate_app_id"


def test_unknown_error_code_is_rejected() -> None:
    with pytest.raises(ValueError):
        ApiError("not_in_table", "x")


def test_error_table_matches_design() -> None:
    assert ERROR_STATUS["tenant_selection_required"] == 400
    assert ERROR_STATUS["payload_too_large"] == 413
    assert ERROR_STATUS["storage_unavailable"] == 503
    assert "containment_disabled" in ERROR_STATUS
    assert "containment_policy_misconfigured" in ERROR_STATUS


def test_unhandled_exception_is_a_500_envelope_and_logs_redacted_stack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOGO_STORAGE_SECRET_KEY_CLOUD", CANARY)
    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Capture()
    logger = logging.getLogger("zogo_api.request")
    logger.addHandler(handler)
    try:
        response = make_client().get(
            f"{API_PREFIX}/boom", headers={"X-Correlation-ID": "boom-corr-001"}
        )
    finally:
        logger.removeHandler(handler)

    envelope = parse_envelope(response.json())
    assert response.status_code == 500
    assert envelope.error.code == "internal_error"
    assert envelope.error.message == "Internal server error"
    assert envelope.error.correlation_id == "boom-corr-001"
    assert response.headers["X-Correlation-ID"] == "boom-corr-001"
    assert CANARY not in response.text

    assert records, "the stack trace must be logged"
    line = JsonFormatter().format(records[0])
    assert CANARY not in line
    payload = json.loads(line)
    assert payload["level"] == "ERROR"
    assert "RuntimeError" in payload["exception"]


def test_startup_hooks_run_when_the_server_starts() -> None:
    started: list[str] = []
    with make_client(started=started) as client:
        client.get(f"{API_PREFIX}/ping")
    assert started == ["hook"]


@pytest.fixture
def restore_root_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_invalid_settings_exit_before_the_app_is_built(
    monkeypatch: pytest.MonkeyPatch,
    restore_root_logging: None,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ZOGO_ENV", "not-an-environment")
    monkeypatch.setenv("ZOGO_AUTH_MODE", "local_test")
    monkeypatch.setenv("ZOGO_DATABASE_URL", "postgresql://u:secretvalue99@h/db")
    with pytest.raises(SystemExit) as exit_info:
        create_app_from_env()
    assert exit_info.value.code != 0
    err = capfd.readouterr().err
    assert "ZOGO_ENV" in err
    assert "not-an-environment" not in err
    assert "secretvalue99" not in err


def test_production_with_local_test_auth_exits_non_zero(
    monkeypatch: pytest.MonkeyPatch,
    restore_root_logging: None,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ZOGO_ENV", "production")
    monkeypatch.setenv("ZOGO_AUTH_MODE", "local_test")
    monkeypatch.setenv("ZOGO_DATABASE_URL", "postgresql://u:secretvalue99@h/db")
    with pytest.raises(SystemExit) as exit_info:
        create_app_from_env()
    assert exit_info.value.code != 0
    assert re.search(r"insecure_auth_mode", capfd.readouterr().err)
