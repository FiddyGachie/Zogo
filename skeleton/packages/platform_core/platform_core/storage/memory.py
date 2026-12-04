"""In-memory Storage_Adapter fake (R13.7). For tests and local use only; data is process-local."""

from __future__ import annotations

import hashlib
import threading
from typing import Literal

from platform_core.repositories.errors import NotFound
from platform_core.request_context import RequestContext
from platform_core.storage.adapter import (
    PutResult,
    build_key,
    validate_expires_seconds,
)


class InMemoryStorageAdapter:
    """Dictionary-backed adapter with the same semantics as the S3 adapter."""

    def __init__(self, base_url: str = "memory://storage") -> None:
        self._base_url = base_url.rstrip("/")
        self._objects: dict[str, tuple[bytes, str]] = {}
        self._lock = threading.Lock()

    def put(
        self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str
    ) -> PutResult:
        key = build_key(ctx, relative_key)
        payload = bytes(data)
        with self._lock:
            self._objects[key] = (payload, content_type)
        return PutResult(key=key, sha256=hashlib.sha256(payload).hexdigest(), size=len(payload))

    def get(self, ctx: RequestContext, relative_key: str) -> bytes:
        key = build_key(ctx, relative_key)
        with self._lock:
            found = self._objects.get(key)
        if found is None:
            raise NotFound
        return found[0]

    def delete(self, ctx: RequestContext, relative_key: str) -> None:
        key = build_key(ctx, relative_key)
        with self._lock:
            if key not in self._objects:
                raise NotFound
            del self._objects[key]

    def signed_url(
        self,
        ctx: RequestContext,
        relative_key: str,
        method: Literal["GET", "PUT"],
        expires_seconds: int,
    ) -> str:
        validate_expires_seconds(expires_seconds)
        key = build_key(ctx, relative_key)
        if method not in ("GET", "PUT"):
            raise ValueError("method must be GET or PUT")
        if method == "GET":
            with self._lock:
                if key not in self._objects:
                    raise NotFound
        return f"{self._base_url}/{key}?method={method}&expires={expires_seconds}"

    def content_type(self, ctx: RequestContext, relative_key: str) -> str:
        """Return the stored content type (test helper). Raises ``NotFound`` when absent."""
        key = build_key(ctx, relative_key)
        with self._lock:
            found = self._objects.get(key)
        if found is None:
            raise NotFound
        return found[1]
