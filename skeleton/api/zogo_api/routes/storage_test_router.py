"""Test-only storage routes under ``/api/v1/_test/storage`` (Requirements 13.3, 13.5, 13.8, 13.10).

Mounted by the factory only when ``ZOGO_ENV`` is ``local`` or ``test``; in every other
environment the paths do not exist and the standard 404 ``not_found`` envelope is returned.
``app_id`` comes from the route only (R9.9) and the tenant from the Request_Context, so a request
can address no other tenant's or app's prefix. ``relative_key`` is a query parameter.
"""

from __future__ import annotations

from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from platform_core.permissions import Permission, is_allowed
from platform_core.request_context import RequestContext
from platform_core.storage import StorageAdapter, check_size, put_object
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from ..dependencies import require
from ..errors import ApiError

TEST_STORAGE_ENVIRONMENTS: Final = frozenset({"local", "test"})
DEFAULT_CONTENT_TYPE: Final = "application/octet-stream"

RelativeKey = Annotated[str, Query(alias="key")]


class PutResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str
    size: int


class SignedUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


def get_storage(request: Request) -> StorageAdapter:
    adapter: StorageAdapter | None = getattr(request.app.state, "storage", None)
    if adapter is None:
        raise RuntimeError("storage adapter is not configured")
    return adapter


def get_max_object_bytes(request: Request) -> int:
    value: int = request.app.state.settings.storage_max_object_bytes
    return value


async def _read_capped(request: Request, max_bytes: int) -> bytes:
    """Read the body, stopping as soon as it exceeds ``max_bytes`` (nothing is written)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit():
        check_size(int(declared), max_bytes)
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        check_size(len(received), max_bytes)
    return bytes(received)


def build_router() -> APIRouter:
    router = APIRouter(prefix="/_test/storage/{app_id}", include_in_schema=False)

    @router.put("/object", status_code=201, response_model=PutResponse)
    async def put_object_route(
        request: Request,
        key: RelativeKey,
        ctx: Annotated[RequestContext, Depends(require(Permission.STORAGE_WRITE))],
        adapter: Annotated[StorageAdapter, Depends(get_storage)],
        max_bytes: Annotated[int, Depends(get_max_object_bytes)],
    ) -> PutResponse:
        data = await _read_capped(request, max_bytes)
        content_type = request.headers.get("content-type", DEFAULT_CONTENT_TYPE)
        result = await run_in_threadpool(
            lambda: put_object(adapter, ctx, key, data, content_type, max_bytes=max_bytes)
        )
        return PutResponse(sha256=result.sha256, size=result.size)

    @router.get("/object")
    async def get_object_route(
        key: RelativeKey,
        ctx: Annotated[RequestContext, Depends(require(Permission.STORAGE_READ))],
        adapter: Annotated[StorageAdapter, Depends(get_storage)],
    ) -> Response:
        data = await run_in_threadpool(adapter.get, ctx, key)
        return Response(content=data, media_type=DEFAULT_CONTENT_TYPE)

    @router.delete("/object", status_code=204)
    async def delete_object_route(
        key: RelativeKey,
        ctx: Annotated[RequestContext, Depends(require(Permission.STORAGE_WRITE))],
        adapter: Annotated[StorageAdapter, Depends(get_storage)],
    ) -> Response:
        await run_in_threadpool(adapter.delete, ctx, key)
        return Response(status_code=204)

    @router.get("/signed-url", response_model=SignedUrlResponse)
    async def signed_url_route(
        key: RelativeKey,
        method: Annotated[Literal["GET", "PUT"], Query()],
        expires_seconds: Annotated[int, Query(ge=1, le=900)],
        ctx: Annotated[RequestContext, Depends(require(Permission.STORAGE_READ))],
        adapter: Annotated[StorageAdapter, Depends(get_storage)],
    ) -> SignedUrlResponse:
        if method == "PUT" and not is_allowed(ctx.role, Permission.STORAGE_WRITE):
            # Signing a write URL is a write capability.
            raise ApiError("forbidden", "Forbidden")
        url = await run_in_threadpool(adapter.signed_url, ctx, key, method, expires_seconds)
        return SignedUrlResponse(url=url)

    return router
