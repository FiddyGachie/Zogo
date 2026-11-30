"""``GET /api/v1/apps`` and ``POST /api/v1/apps/registrations`` (Requirements 8.13 to 8.16)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Request
from platform_core.permissions import Permission
from platform_core.registry import AppManifest, AppRegistry, ManifestError
from platform_core.request_context import PlatformDirectory, RequestContext
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from ..dependencies import get_directory, require
from ..errors import ApiError

REGISTRATION_ENVIRONMENTS: Final = frozenset({"local", "test"})

_MESSAGES: Final = {
    "invalid_manifest": "Invalid app manifest",
    "unsupported_manifest_version": "Unsupported manifest version",
    "unknown_module": "Manifest names a module outside the app's allowlist",
    "duplicate_app_id": "App already registered",
}
_DETAIL_KEYS: Final = {
    "invalid_manifest": "path",
    "unsupported_manifest_version": "supported_version",
    "unknown_module": "module",
    "duplicate_app_id": "app_id",
}


class AppSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str
    display_name: str
    manifest_version: int


def summarize(manifest: AppManifest) -> AppSummary:
    return AppSummary(
        app_id=manifest.app_id,
        display_name=manifest.display_name,
        manifest_version=manifest.manifest_version,
    )


def manifest_api_error(error: ManifestError) -> ApiError:
    """Map a ``ManifestError`` to the error table. Details hold paths and names, never values."""
    key = _DETAIL_KEYS[error.code]
    return ApiError(
        error.code,
        _MESSAGES[error.code],
        details=[{key: detail} for detail in error.details],
    )


def get_registry(request: Request) -> AppRegistry:
    registry: AppRegistry | None = getattr(request.app.state, "registry", None)
    if registry is None:
        raise RuntimeError("app registry is not configured")
    return registry


def build_router() -> APIRouter:
    """``GET /apps``: apps both registered in this process and installed for the tenant."""
    router = APIRouter()

    @router.get("/apps", response_model=list[AppSummary])
    async def list_apps(
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        directory: Annotated[PlatformDirectory, Depends(get_directory)],
        registry: Annotated[AppRegistry, Depends(get_registry)],
    ) -> list[AppSummary]:
        installed = set(await run_in_threadpool(directory.installed_apps, ctx.tenant_id))
        return [summarize(m) for m in registry.manifests() if m.app_id in installed]

    return router


def build_registration_router(modules: Mapping[str, object]) -> APIRouter:
    """``POST /apps/registrations``. Mounted by the factory in ``local`` and ``test`` only.

    ``modules`` is the Module_Allowlist that submitted manifests resolve against (R8.6).
    """
    router = APIRouter()

    @router.post("/apps/registrations", status_code=201, response_model=AppSummary)
    async def register_app(
        manifest: dict[str, Any],
        _ctx: Annotated[RequestContext, Depends(require(Permission.APP_INSTALL))],
        registry: Annotated[AppRegistry, Depends(get_registry)],
    ) -> AppSummary:
        try:
            stored = registry.register(manifest, modules=modules)
        except ManifestError as error:
            raise manifest_api_error(error) from None
        return summarize(stored)

    return router
