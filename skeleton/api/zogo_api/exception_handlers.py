"""One mapping from errors to the Error_Envelope (Requirements 3.4, 3.6, 3.7, 11.10, 11.11).

Unhandled exceptions are converted by ``CorrelationMiddleware`` (it must run outside the
framework's error layer so the correlation header is still set).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from platform_core.auth import AuthFailure
from platform_core.repositories.errors import InvalidPageError, NotFound, TenantMismatchError
from platform_core.storage import InvalidStorageKeyError, ObjectTooLargeError, StorageUnavailable
from starlette.exceptions import HTTPException as StarletteHTTPException
from zogo_observability import get_correlation_id

from .errors import (
    GENERIC_HTTP_ERROR,
    STATUS_CODE_NAMES,
    ApiError,
    ErrorBody,
    ErrorEnvelope,
)

_AUTH_MESSAGES = {
    "unauthenticated": "Authentication required",
    "provider_unavailable": "Authentication provider unavailable",
}


def envelope_response(
    status_code: int,
    code: str,
    message: str,
    *,
    details: list[dict[str, Any]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            correlation_id=get_correlation_id(),
            details=details or [],
        )
    )
    return JSONResponse(
        envelope.model_dump(mode="json"),
        status_code=status_code,
        headers=dict(headers) if headers else None,
    )


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    return envelope_response(
        exc.status_code, exc.code, exc.message, details=exc.details, headers=exc.headers
    )


async def _auth_failure(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AuthFailure):
        raise exc
    # Nothing about the token, issuer, audience or library error is copied (R3.7).
    if exc.reason == "provider_unavailable":
        return envelope_response(
            503, "auth_provider_unavailable", _AUTH_MESSAGES["provider_unavailable"]
        )
    return envelope_response(
        401,
        "unauthenticated",
        _AUTH_MESSAGES["unauthenticated"],
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _http_exception(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    status = exc.status_code
    code = STATUS_CODE_NAMES.get(status, GENERIC_HTTP_ERROR)
    headers = dict(exc.headers) if exc.headers else {}
    if status == 401:
        headers.setdefault("WWW-Authenticate", "Bearer")
    # The framework's detail text can echo input; use a fixed message per status.
    message = _HTTP_MESSAGES.get(status, "Request failed")
    return envelope_response(status, code, message, headers=headers)


_HTTP_MESSAGES = {
    401: _AUTH_MESSAGES["unauthenticated"],
    403: "Forbidden",
    404: "Not found",
    405: "Method not allowed",
    413: "Payload too large",
    422: "Request validation failed",
}


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    # Only ``loc`` and ``msg``: submitted input values are never echoed (R11.11).
    details = [{"loc": list(error["loc"]), "msg": str(error["msg"])} for error in exc.errors()]
    return envelope_response(422, "validation_error", "Request validation failed", details=details)


async def _not_found(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, NotFound):
        raise exc
    # Same status, code and message as the framework 404, whatever the cause (R6.3).
    return envelope_response(404, "not_found", _HTTP_MESSAGES[404])


async def _tenant_mismatch(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, TenantMismatchError):
        raise exc
    return envelope_response(403, "forbidden", _HTTP_MESSAGES[403])


async def _invalid_page(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, InvalidPageError):
        raise exc
    details = [{"loc": ["query", exc.field], "msg": "Invalid page parameter"}]
    return envelope_response(422, "validation_error", _HTTP_MESSAGES[422], details=details)


async def _invalid_storage_key(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, InvalidStorageKeyError):
        raise exc
    # The rejected key is never echoed (R13.3).
    return envelope_response(422, "invalid_storage_key", "Invalid storage key")


async def _storage_unavailable(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StorageUnavailable):
        raise exc
    # No endpoint, bucket or key in the body (R13.10).
    return envelope_response(503, "storage_unavailable", "Storage unavailable")


async def _object_too_large(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ObjectTooLargeError):
        raise exc
    return envelope_response(413, "payload_too_large", _HTTP_MESSAGES[413])


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(InvalidStorageKeyError, _invalid_storage_key)
    app.add_exception_handler(StorageUnavailable, _storage_unavailable)
    app.add_exception_handler(ObjectTooLargeError, _object_too_large)
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(AuthFailure, _auth_failure)
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(NotFound, _not_found)
    app.add_exception_handler(TenantMismatchError, _tenant_mismatch)
    app.add_exception_handler(InvalidPageError, _invalid_page)
