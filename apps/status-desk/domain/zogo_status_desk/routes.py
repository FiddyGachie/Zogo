"""HTTP routes for Status Desk, mounted by the API under ``/api/v1/status-desk``.

The tenant comes from ``RequestContext`` (derived server-side from the authenticated identity),
never from a header or body the client controls. ``require_app`` checks the ``X-Zogo-App``
header against the tenant's installations, and this module additionally requires the header to
name ``status_desk`` so an installed sibling app cannot reach these routes.

Data source: the fixed demo components in ``demo_data`` (no create endpoints). The
``app_status_desk`` schema exists and is seeded by ``zogo_status_desk.seed``, but the API does
not yet read it; see ``docs`` limitations.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from platform_core.request_context import RequestContext
from zogo_api.dependencies import get_request_context, require_app
from zogo_api.errors import ApiError

from .repository import Component, DemoComponentRepository, TenantRepository

APP_ID = "status_desk"
MODULE_NAME = "status_desk_routes"


def create_store() -> TenantRepository:
    """Called once at API startup; kept in ``app.state.module_stores``."""
    return DemoComponentRepository()


def _repository(request: Request) -> TenantRepository:
    stores = getattr(request.app.state, "module_stores", {})
    store = stores.get(APP_ID, {}).get(MODULE_NAME)
    if store is None or not hasattr(store, "list_components"):
        raise RuntimeError("status_desk route store is not configured")
    repository: TenantRepository = store
    return repository


def _row(component: Component) -> dict[str, object]:
    return {
        "component_id": str(component.component_id),
        "name": component.name,
        "status": component.status,
    }


def build_router() -> APIRouter:
    router = APIRouter(prefix="/status-desk", tags=["status-desk"])

    @router.get("/components")
    async def list_components(
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        if app_id != APP_ID:
            raise ApiError("not_found", "Not found")
        components = _repository(request).list_components(ctx.tenant_id)
        return {"app_id": APP_ID, "components": [_row(item) for item in components]}

    return router
