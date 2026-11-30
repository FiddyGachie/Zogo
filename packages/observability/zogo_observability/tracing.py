"""Optional OpenTelemetry tracing (Requirements 12.1, 12.3 to 12.6).

Tracing is a no-op until :func:`configure_tracing` installs a provider. The provider is held
in this module and is not registered as the process-global provider, so tests can install
and reset their own. An OTLP exporter exists only when an endpoint is passed in; otherwise no
exporter is created and no outbound connection opens (R12.4).

Span attributes are set only from an allowlist of keys, and string values go through the
:class:`Redactor` before they are set (R12.6).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Final

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Span, Tracer
from opentelemetry.util.types import AttributeValue

from .redaction import Redactor

ATTR_CORRELATION_ID: Final = "zogo.correlation_id"
ATTR_TENANT_ID: Final = "zogo.tenant_id"
ATTR_APP_ID: Final = "zogo.app_id"
ATTR_MISSION_ID: Final = "zogo.mission_id"
ATTR_TASK_ID: Final = "zogo.task_id"
ATTR_RUN_ID: Final = "zogo.run_id"
ATTR_PROFILE_ID: Final = "zogo.profile_id"
ATTR_PROVIDER_ID: Final = "zogo.provider_id"
ATTR_TOKENS_IN: Final = "zogo.tokens_in"
ATTR_TOKENS_OUT: Final = "zogo.tokens_out"
ATTR_OUTCOME: Final = "zogo.outcome"
ATTR_TOOL_NAME: Final = "zogo.tool_name"
ATTR_TOOL_VERSION: Final = "zogo.tool_version"
ATTR_STATUS: Final = "zogo.status"
ATTR_ERROR_CODE: Final = "zogo.error_code"
ATTR_HTTP_METHOD: Final = "http.request.method"
ATTR_HTTP_ROUTE: Final = "http.route"
ATTR_HTTP_STATUS: Final = "http.response.status_code"

ALLOWED_ATTRIBUTE_KEYS: Final = frozenset(
    {
        ATTR_CORRELATION_ID,
        ATTR_TENANT_ID,
        ATTR_APP_ID,
        ATTR_MISSION_ID,
        ATTR_TASK_ID,
        ATTR_RUN_ID,
        ATTR_PROFILE_ID,
        ATTR_PROVIDER_ID,
        ATTR_TOKENS_IN,
        ATTR_TOKENS_OUT,
        ATTR_OUTCOME,
        ATTR_TOOL_NAME,
        ATTR_TOOL_VERSION,
        ATTR_STATUS,
        ATTR_ERROR_CODE,
        ATTR_HTTP_METHOD,
        ATTR_HTTP_ROUTE,
        ATTR_HTTP_STATUS,
    }
)

SERVICE_NAME: Final = "zogo-api"
OTLP_TRACES_PATH: Final = "/v1/traces"
WARNING_INTERVAL_SECONDS: Final = 60.0
EXPORT_TIMEOUT_SECONDS: Final = 5

_logger = logging.getLogger("zogo_observability.tracing")
_redactor = Redactor()
_provider: TracerProvider | None = None


class RateLimitedWarner:
    """Write at most one WARNING per ``interval`` seconds, naming only the failure class."""

    def __init__(
        self,
        logger: logging.Logger,
        *,
        interval: float = WARNING_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._logger = logger
        self._interval = interval
        self._clock = clock
        self._last: float | None = None

    def warn(self, failure_class: str) -> bool:
        """Log the warning if the interval has passed. Returns whether a record was written."""
        now = self._clock()
        if self._last is not None and now - self._last < self._interval:
            return False
        self._last = now
        self._logger.warning("span export failed: %s", failure_class)
        return True


class GuardedSpanExporter(SpanExporter):
    """Wrap an exporter so a failure never raises and is reported at most once per interval.

    Only the exception class name is logged: exception text can contain the endpoint URL
    and its credentials (R12.5).
    """

    def __init__(self, inner: SpanExporter, warner: RateLimitedWarner | None = None) -> None:
        self._inner = inner
        self._warner = warner if warner is not None else RateLimitedWarner(_logger)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            result = self._inner.export(spans)
        except Exception as error:
            self._warner.warn(type(error).__name__)
            return SpanExportResult.FAILURE
        if result is not SpanExportResult.SUCCESS:
            self._warner.warn("ExportFailure")
        return result

    def shutdown(self) -> None:
        try:
            self._inner.shutdown()
        except Exception as error:
            self._warner.warn(type(error).__name__)

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return self._inner.force_flush(timeout_millis)
        except Exception as error:
            self._warner.warn(type(error).__name__)
            return False


def _otlp_traces_url(endpoint: str) -> str:
    base = endpoint.rstrip("/")
    return base if base.endswith(OTLP_TRACES_PATH) else base + OTLP_TRACES_PATH


def configure_tracing(
    endpoint: str | None = None,
    *,
    span_exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Install the tracer provider and return it, or return ``None`` and stay a no-op.

    ``endpoint`` is the value of ``OTEL_EXPORTER_OTLP_ENDPOINT``. When it is set, a
    ``BatchSpanProcessor`` with the OTLP HTTP exporter is installed. ``span_exporter`` is for
    tests: it is attached with a synchronous processor and no OTLP exporter is built. With
    neither argument, nothing is installed and no connection can open (R12.4).
    """
    global _provider
    reset_tracing()
    configured = endpoint.strip() if endpoint else ""
    if span_exporter is None and not configured:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
    if span_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        otlp = OTLPSpanExporter(
            endpoint=_otlp_traces_url(configured), timeout=EXPORT_TIMEOUT_SECONDS
        )
        provider.add_span_processor(BatchSpanProcessor(GuardedSpanExporter(otlp)))
    _provider = provider
    return provider


def reset_tracing() -> None:
    """Shut down and remove the installed provider, returning to the no-op state."""
    global _provider
    provider, _provider = _provider, None
    if provider is not None:
        provider.shutdown()


def tracing_enabled() -> bool:
    return _provider is not None


def get_tracer() -> Tracer:
    """The tracer of the installed provider, or a tracer that records nothing."""
    if _provider is None:
        return trace.NoOpTracer()
    return _provider.get_tracer("zogo")


def _safe_value(value: AttributeValue) -> AttributeValue:
    if isinstance(value, str):
        redacted: str = _redactor.redact_text(value)
        return redacted
    return value


def set_span_attributes(span: Span, attributes: Mapping[str, AttributeValue | None]) -> None:
    """Set allowlisted attributes. Unknown keys and ``None`` values are dropped."""
    for key, value in attributes.items():
        if value is None or key not in ALLOWED_ATTRIBUTE_KEYS:
            continue
        span.set_attribute(key, _safe_value(value))


@contextmanager
def start_span(
    name: str,
    *,
    correlation_id: str,
    tenant_id: str | None = None,
    app_id: str | None = None,
    mission_id: str | None = None,
    task_id: str | None = None,
    attributes: Mapping[str, AttributeValue | None] | None = None,
) -> Iterator[Span]:
    """Start a span carrying the ZOGO identifiers, for mission, task, agent and tool boundaries."""
    with get_tracer().start_as_current_span(name) as span:
        set_span_attributes(
            span,
            {
                **(attributes or {}),
                ATTR_CORRELATION_ID: correlation_id,
                ATTR_TENANT_ID: tenant_id,
                ATTR_APP_ID: app_id,
                ATTR_MISSION_ID: mission_id,
                ATTR_TASK_ID: task_id,
            },
        )
        yield span


@contextmanager
def mission_span(
    *,
    correlation_id: str,
    tenant_id: str,
    app_id: str,
    mission_id: str,
) -> Iterator[Span]:
    with start_span(
        "mission",
        correlation_id=correlation_id,
        tenant_id=tenant_id,
        app_id=app_id,
        mission_id=mission_id,
    ) as span:
        yield span


@contextmanager
def task_span(
    *,
    correlation_id: str,
    tenant_id: str,
    app_id: str,
    mission_id: str,
    task_id: str,
) -> Iterator[Span]:
    with start_span(
        "task",
        correlation_id=correlation_id,
        tenant_id=tenant_id,
        app_id=app_id,
        mission_id=mission_id,
        task_id=task_id,
    ) as span:
        yield span


@contextmanager
def agent_run_span(
    *,
    correlation_id: str,
    tenant_id: str,
    app_id: str,
    mission_id: str,
    task_id: str | None = None,
) -> Iterator[Span]:
    with start_span(
        "agent_run",
        correlation_id=correlation_id,
        tenant_id=tenant_id,
        app_id=app_id,
        mission_id=mission_id,
        task_id=task_id,
    ) as span:
        yield span


@contextmanager
def tool_invocation_span(
    *,
    correlation_id: str,
    tenant_id: str,
    app_id: str,
    mission_id: str,
    task_id: str,
) -> Iterator[Span]:
    with start_span(
        "tool_invocation",
        correlation_id=correlation_id,
        tenant_id=tenant_id,
        app_id=app_id,
        mission_id=mission_id,
        task_id=task_id,
    ) as span:
        yield span
