"""``GET /api/v1/me`` (Requirement 5.3)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from platform_core.permissions import Permission
from platform_core.request_context import PlatformDirectory, RequestContext
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from ..dependencies import get_directory, require


class MeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issuer: str
    subject: str
    tenant_id: str
    tenant_name: str
    role: str
    apps: list[str]


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/me", response_model=MeResponse)
    async def me(
        ctx: Annotated[RequestContext, Depends(require(Permission.TENANT_READ))],
        directory: Annotated[PlatformDirectory, Depends(get_directory)],
    ) -> MeResponse:
        apps = await run_in_threadpool(directory.installed_apps, ctx.tenant_id)
        return MeResponse(
            issuer=ctx.issuer,
            subject=ctx.subject,
            tenant_id=str(ctx.tenant_id),
            tenant_name=ctx.tenant_name,
            role=ctx.role.value,
            apps=list(apps),
        )

    return router
