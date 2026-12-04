"""HTTP routes for {{app_title}}. Mounted by the API under ``/api/v1/{{app_id}}``.

Rules every route follows (see ``apps/zogo-cloud/domain/zogo_cloud/routes.py``):

* The tenant comes from ``RequestContext`` (``get_request_context``), derived server-side from
  the authenticated identity. A tenant or app id in a request body is rejected by the platform.
* ``require_app`` checks the ``X-Zogo-App`` header against the tenant's installed apps. This
  module additionally checks that the header names *this* app, so an installed sibling app
  cannot reach these routes.
* Routes translate HTTP only. Business rules live in ``services``. Failures raise ``ApiError``,
  which the platform renders as the Error_Envelope
  ``{"error": {"code", "message", "correlation_id", "details"}}``.
* Routes import no database session or engine.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from zogo_api.dependencies import get_request_context, require_app
from zogo_api.errors import ApiError

from .models import {{AppTitle}}Item, {{AppTitle}}ItemCreate
from .services import {{AppTitle}}DomainError, {{AppTitle}}Service, default_service

APP_ID = "{{app_id}}"
MODULE_NAME = "{{app_id}}_routes"

# Domain error code -> platform error code (must exist in zogo_api.errors.ERROR_STATUS).
_ERROR_CODES = {
    "item_not_found": "not_found",
    "item_name_exists": "validation_error",
}


def create_store() -> {{AppTitle}}Service:
    """Called once at API startup. The result is kept in ``app.state.module_stores``."""
    return default_service()


def _service(request: Request) -> {{AppTitle}}Service:
    stores = getattr(request.app.state, "module_stores", {})
    store = stores.get(APP_ID, {}).get(MODULE_NAME)
    if not isinstance(store, {{AppTitle}}Service):
        raise RuntimeError("{{app_id}} route store is not configured")
    return store


def _require_app_id(app_id: str) -> None:
    if app_id != APP_ID:
        raise ApiError("not_found", "Not found")


def _require_write(ctx: RequestContext) -> None:
    if ctx.role not in (Role.MEMBER, Role.ADMIN, Role.OWNER):
        raise ApiError("forbidden", "Forbidden")


def _api_error(error: {{AppTitle}}DomainError) -> ApiError:
    code = _ERROR_CODES.get(error.code, "validation_error")
    return ApiError(code, error.code.replace("_", " ").capitalize())


def build_router() -> APIRouter:
    router = APIRouter(prefix="/{{app_id}}")

    @router.get("/items", response_model=list[{{AppTitle}}Item])
    async def list_items(
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        app_id: Annotated[str, Depends(require_app)],
    ) -> list[{{AppTitle}}Item]:
        _require_app_id(app_id)
        return _service(request).list_items(ctx.tenant_id)

    @router.post("/items", status_code=201, response_model={{AppTitle}}Item)
    async def create_item(
        body: {{AppTitle}}ItemCreate,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        app_id: Annotated[str, Depends(require_app)],
    ) -> {{AppTitle}}Item:
        _require_app_id(app_id)
        _require_write(ctx)
        try:
            return _service(request).create_item(ctx.tenant_id, body)
        except {{AppTitle}}DomainError as error:
            raise _api_error(error) from None

    @router.get("/items/{item_id}", response_model={{AppTitle}}Item)
    async def get_item(
        item_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        app_id: Annotated[str, Depends(require_app)],
    ) -> {{AppTitle}}Item:
        _require_app_id(app_id)
        try:
            return _service(request).get_item(ctx.tenant_id, item_id)
        except {{AppTitle}}DomainError as error:
            raise _api_error(error) from None

    return router
