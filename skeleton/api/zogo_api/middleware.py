"""Correlation ID middleware (Requirements 11.2, 11.3, 11.4, 11.9).

Pure ASGI, so the ``contextvars`` binding made here is visible to route handlers, exception
handlers and background tasks that run inside the request.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Final

from opentelemetry.trace import SpanKind, Status, StatusCode
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from zogo_observability import (
    ATTR_CORRELATION_ID,
    ATTR_HTTP_METHOD,
    ATTR_HTTP_ROUTE,
    ATTR_HTTP_STATUS,
    bind_log_context,
    get_tracer,
    set_span_attributes,
    tracing_enabled,
)
from zogo_observability.context import NO_CORRELATION_ID

from .errors import INTERNAL_ERROR_MESSAGE, ErrorBody, ErrorEnvelope

CORRELATION_HEADER: Final = "X-Correlation-ID"
_VALID_CORRELATION_ID: Final = re.compile(r"[A-Za-z0-9._-]{8,64}")

_logger = logging.getLogger("zogo_api.request")


def select_correlation_id(candidate: str | None) -> str:
    """Return ``candidate`` when it is well formed, otherwise a new UUID v4."""
    if candidate is not None and _VALID_CORRELATION_ID.fullmatch(candidate) is not None:
        return candidate
    return str(uuid.uuid4())


def internal_error_body(correlation_id: str) -> bytes:
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code="internal_error",
            message=INTERNAL_ERROR_MESSAGE,
            correlation_id=correlation_id,
        )
    )
    return envelope.model_dump_json().encode("utf-8")


def route_template(scope: Scope) -> str | None:
    """The matched route as a template such as ``/api/v1/missions/{mission_id}``.

    Nested routers expose only their own relative template, so the mount prefix is
    recovered from the concrete path. Templates, never concrete paths, keep span
    cardinality low and keep identifiers out of the ``http.route`` attribute.
    """
    route = scope.get("route")
    template = getattr(route, "path_format", None)
    if not isinstance(template, str):
        return None
    params = {str(k): str(v) for k, v in scope.get("path_params", {}).items()}
    path = str(scope.get("path", ""))
    try:
        tail = template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template
    if tail and path.endswith(tail):
        return path[: len(path) - len(tail)] + template
    return template


class OtelMiddleware:
    """One server span per HTTP request (Requirement 12.2).

    Must sit inside :class:`CorrelationMiddleware` so the correlation ID is already in
    ``scope["state"]``. With no tracer provider installed it passes straight through.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not tracing_enabled():
            await self.app(scope, receive, send)
            return

        method = str(scope["method"])
        correlation_id = str(scope.get("state", {}).get("correlation_id", NO_CORRELATION_ID))
        status_code = 0

        async def send_recording(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        with get_tracer().start_as_current_span(method, kind=SpanKind.SERVER) as span:
            try:
                await self.app(scope, receive, send_recording)
            except Exception:
                status_code = 500
                raise
            finally:
                route_path = route_template(scope)
                set_span_attributes(
                    span,
                    {
                        ATTR_HTTP_METHOD: method,
                        ATTR_HTTP_ROUTE: route_path if isinstance(route_path, str) else None,
                        ATTR_HTTP_STATUS: status_code or None,
                        ATTR_CORRELATION_ID: correlation_id,
                    },
                )
                if isinstance(route_path, str):
                    span.update_name(f"{method} {route_path}")
                if status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))


class CorrelationMiddleware:
    """Bind the correlation ID, echo it on every response and turn crashes into a 500 envelope."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        correlation_id = select_correlation_id(Headers(scope=scope).get(CORRELATION_HEADER))
        scope.setdefault("state", {})["correlation_id"] = correlation_id
        started = False

        async def send_with_header(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)[CORRELATION_HEADER] = correlation_id
            await send(message)

        with bind_log_context(correlation_id=correlation_id):
            try:
                await self.app(scope, receive, send_with_header)
            except Exception:
                # The stack goes through the JsonFormatter, which applies the Redactor (R11.9).
                _logger.error("unhandled exception", exc_info=True)
                if started or scope["type"] != "http":
                    raise
                body = internal_error_body(correlation_id)
                await send_with_header(
                    {
                        "type": "http.response.start",
                        "status": 500,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
