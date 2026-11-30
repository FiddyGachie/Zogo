from __future__ import annotations

from fastapi import APIRouter, Header

from .demo_data import component_rows


router = APIRouter(prefix="/status-desk", tags=["status-desk"])


@router.get("/components")
async def list_components(x_tenant_id: str | None = Header(default=None)) -> dict[str, object]:
    del x_tenant_id
    return {"app_id": "status_desk", "components": component_rows()}
