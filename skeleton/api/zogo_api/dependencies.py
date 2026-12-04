"""Request-context dependencies (Requirements 3.1, 3.5, 5.3 to 5.10, 8.14, 9.9, 18.5).

Order for every protected route: ``require_auth`` (bearer token to Identity), then
``get_request_context`` (memberships for that Identity only, ``resolve_tenant``, installed-app
check), then ``reject_client_tenant_id`` and the permission check in ``require``.
Blocking database reads run in the thread pool.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from platform_core.auth import AuthAdapter, AuthFailure, Identity
from platform_core.permissions import Permission, Role, is_allowed
from platform_core.request_context import PlatformDirectory, RequestContext
from platform_core.tenant_resolution import (
    TenantResolutionError,
    load_memberships,
    resolve_tenant,
)
from starlette.concurrency import run_in_threadpool
from zogo_observability import bind_log_context, get_correlation_id

from .errors import ApiError

API_PREFIX: Final = "/api/v1"
TENANT_HEADER: Final = "X-Zogo-Tenant"
TENANT_FIELD: Final = "tenant_id"
APP_PATH_PARAMETER: Final = "app_id"
APP_HEADER: Final = "X-Zogo-App"
_IDENTITY_STATE: Final = "zogo_identity"

_RESOLUTION_MESSAGES: Final = {
    "tenant_not_permitted": "Tenant not permitted",
    "tenant_selection_required": "Tenant selection required",
    "no_membership": "No membership",
}


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or token != token.strip() or " " in token:
        raise AuthFailure("unauthenticated")
    return token


async def require_auth(request: Request) -> Identity:
    """Authenticate the bearer token. Raises ``AuthFailure``; nothing about the token is kept."""
    cached = getattr(request.state, _IDENTITY_STATE, None)
    if isinstance(cached, Identity):
        return cached
    adapter: AuthAdapter = request.app.state.auth_adapter
    identity = await adapter.authenticate(_bearer_token(request))
    setattr(request.state, _IDENTITY_STATE, identity)
    return identity


def get_directory(request: Request) -> PlatformDirectory:
    directory: PlatformDirectory | None = getattr(request.app.state, "directory", None)
    if directory is None:
        raise RuntimeError("platform directory is not configured")
    return directory


async def get_request_context(
    request: Request,
    identity: Annotated[Identity, Depends(require_auth)],
    directory: Annotated[PlatformDirectory, Depends(get_directory)],
) -> AsyncIterator[RequestContext]:
    """Derive the Request_Context from server-side facts only (R5.8)."""
    memberships = await run_in_threadpool(load_memberships, directory.memberships, identity)
    try:
        membership = resolve_tenant(memberships, request.headers.get(TENANT_HEADER))
    except TenantResolutionError as error:
        raise ApiError(error.code, _RESOLUTION_MESSAGES.get(error.code, "Forbidden")) from None

    app_id_value = request.path_params.get(APP_PATH_PARAMETER)
    app_id = app_id_value if isinstance(app_id_value, str) else None
    if app_id is not None:
        installed = await run_in_threadpool(directory.installed_apps, membership.tenant_id)
        if app_id not in installed:
            raise ApiError("not_found", "Not found")

    ctx = RequestContext(
        subject=identity.subject,
        issuer=identity.issuer,
        tenant_id=membership.tenant_id,
        tenant_name=membership.tenant_name,
        app_id=app_id,
        role=membership.role,
        correlation_id=get_correlation_id(),
    )
    with bind_log_context(tenant_id=str(ctx.tenant_id), app_id=ctx.app_id, subject=ctx.subject):
        yield ctx


async def require_app(
    request: Request,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    directory: Annotated[PlatformDirectory, Depends(get_directory)],
) -> str:
    app_id = request.headers.get(APP_HEADER, "").strip()
    if not app_id:
        raise ApiError("app_selection_required", "X-Zogo-App is required")
    installed = await run_in_threadpool(directory.installed_apps, ctx.tenant_id)
    if app_id not in installed:
        raise ApiError("not_found", "Not found")
    # A tenant_id that differs from the context is refused by ``reject_client_tenant_id`` (R2.9);
    # an equal one is ignored. Any app_id is refused here (R2.10).
    if "app_id" in request.query_params:
        raise ApiError("client_app_id_rejected", "app_id must not be supplied by the client")
    if "json" in request.headers.get("content-type", "").lower():
        raw = await request.body()
        if raw:
            try:
                body = json.loads(raw)
                if isinstance(body, dict):
                    if "app_id" in body:
                        raise ApiError(
                            "client_app_id_rejected", "app_id must not be supplied by the client"
                        )

            except ValueError:
                pass
    return app_id


def _differs(value: object, tenant_id: UUID) -> bool:
    try:
        return UUID(str(value)) != tenant_id
    except ValueError:
        return True


def _find_tenant_ids(node: object) -> list[object]:
    found: list[object] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and key.lower() == TENANT_FIELD:
                found.append(value)
            found.extend(_find_tenant_ids(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_find_tenant_ids(item))
    return found


async def reject_client_tenant_id(
    request: Request, ctx: Annotated[RequestContext, Depends(get_request_context)]
) -> None:
    """Reject a ``tenant_id`` in the query or JSON body that differs from the context (R5.9).

    An equal value is allowed and ignored. Unparseable bodies are left to normal validation.
    """
    submitted: list[object] = [
        value for key, value in request.query_params.multi_items() if key.lower() == TENANT_FIELD
    ]
    if "json" in request.headers.get("content-type", "").lower():
        raw = await request.body()
        if raw:
            try:
                submitted.extend(_find_tenant_ids(json.loads(raw)))
            except ValueError:
                pass
    if any(_differs(value, ctx.tenant_id) for value in submitted):
        raise ApiError("client_tenant_id_rejected", "tenant_id must not be supplied by the client")


async def checked_context(
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    _rejected: Annotated[None, Depends(reject_client_tenant_id)],
) -> RequestContext:
    return ctx


def require(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, RequestContext]]:
    """Dependency factory: the context, after the tenant-id check and the permission check."""

    async def dependency(
        ctx: Annotated[RequestContext, Depends(checked_context)],
    ) -> RequestContext:
        if not is_allowed(ctx.role, permission):
            raise ApiError("forbidden", "Forbidden")
        return ctx

    return dependency


def require_roles(
    *roles: Role,
) -> Callable[..., Coroutine[Any, Any, RequestContext]]:
    """Dependency factory: the context, after the tenant-id check, when the role is listed.

    The role comes from the persisted membership of the Request_Context, never from the request.
    """
    allowed = frozenset(roles)

    async def dependency(
        ctx: Annotated[RequestContext, Depends(checked_context)],
    ) -> RequestContext:
        if ctx.role not in allowed:
            raise ApiError("forbidden", "Forbidden")
        return ctx

    return dependency


def create_authenticated_router() -> APIRouter:
    """Router for every ``/api/v1`` route except health: ``require_auth`` is applied globally."""
    return APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_auth)])
