"""Tracing hooks (task 14.1). In-memory exporter only; no collector, no network."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from platform_core.auth import Identity
from zogo_api.main import create_app
from zogo_api.middleware import route_template
from zogo_api.settings import load_settings
from zogo_observability import (
    REDACTED,
    configure_tracing,
    reset_tracing,
    start_span,
    tracing_enabled,
)
from zogo_observability.tracing import GuardedSpanExporter, RateLimitedWarner

CANARY = "canary-secret-value-9f8e7d6c"


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject="alice", issuer="zogo-local")


@pytest.fixture
def exporter() -> Iterator[InMemorySpanExporter]:
    memory = InMemorySpanExporter()
    configure_tracing(span_exporter=memory)
    yield memory
    reset_tracing()


def make_client() -> TestClient:
    settings = load_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_OIDC_ISSUER": "https://issuer.example.com",
            "ZOGO_OIDC_AUDIENCE": "zogo",
            "ZOGO_DATABASE_URL": "postgresql://u:p@localhost:5432/zogo",
        }
    )
    return TestClient(create_app(settings, auth_adapter=FakeAuth()))


def test_no_endpoint_installs_nothing() -> None:
    assert configure_tracing(None) is None
    assert configure_tracing("  ") is None
    assert not tracing_enabled()
    with start_span("noop", correlation_id="c" * 8) as span:
        assert not span.is_recording()


def test_start_span_sets_identifiers(exporter: InMemorySpanExporter) -> None:
    with start_span("mission", correlation_id="corr-12345", tenant_id="t1", app_id="cloud"):
        pass
    (span,) = exporter.get_finished_spans()
    assert span.attributes == {
        "zogo.correlation_id": "corr-12345",
        "zogo.tenant_id": "t1",
        "zogo.app_id": "cloud",
    }


def test_attribute_allowlist_and_redaction(
    exporter: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZOGO_STORAGE_SECRET_KEY_CLOUD", CANARY)
    with start_span(
        "x",
        correlation_id=f"id-{CANARY}",
        attributes={"password": "hunter2hunter2", "http.route": "/ok"},
    ):
        pass
    (span,) = exporter.get_finished_spans()
    attributes = dict(span.attributes or {})
    assert attributes["zogo.correlation_id"] == f"id-{REDACTED}"
    assert attributes["http.route"] == "/ok"
    assert "password" not in attributes


def test_one_server_span_per_request(exporter: InMemorySpanExporter) -> None:
    client = make_client()
    response = client.get("/api/v1/health", headers={"X-Correlation-ID": "corr-abcdef12"})
    assert response.status_code == 200
    (span,) = exporter.get_finished_spans()
    assert span.attributes == {
        "http.request.method": "GET",
        "http.route": "/api/v1/health",
        "http.response.status_code": 200,
        "zogo.correlation_id": "corr-abcdef12",
    }


def test_route_template_restores_mount_prefix() -> None:
    class Route:
        path_format = "/items/{item_id}"

    scope = {
        "route": Route(),
        "path": "/api/v1/items/42",
        "path_params": {"item_id": 42},
    }
    assert route_template(scope) == "/api/v1/items/{item_id}"
    assert route_template({"path": "/x"}) is None


def test_requests_serve_without_tracing() -> None:
    assert make_client().get("/api/v1/health").status_code == 200


class RaisingExporter(SpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        raise ConnectionError("https://user:pw-secret@collector.example/v1/traces")


def test_failed_export_warns_once_per_interval_with_class_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = [0.0]
    warner = RateLimitedWarner(
        logging.getLogger("zogo_observability.tracing"), clock=lambda: now[0]
    )
    guarded = GuardedSpanExporter(RaisingExporter(), warner)
    with caplog.at_level(logging.WARNING, logger="zogo_observability.tracing"):
        assert guarded.export([]) is SpanExportResult.FAILURE
        assert guarded.export([]) is SpanExportResult.FAILURE
        now[0] = 61.0
        assert guarded.export([]) is SpanExportResult.FAILURE
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["span export failed: ConnectionError"] * 2
    assert "pw-secret" not in caplog.text


def test_configure_with_endpoint_builds_otlp_exporter_without_connecting() -> None:
    provider = configure_tracing("http://collector.invalid:4318")
    try:
        assert provider is not None
        assert tracing_enabled()
    finally:
        reset_tracing()
    assert not tracing_enabled()
