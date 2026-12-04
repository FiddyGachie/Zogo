"""Storage service rules (Requirement 13.5): the object size cap is enforced before any write."""

from __future__ import annotations

from platform_core.request_context import RequestContext
from platform_core.storage.adapter import PutResult, StorageAdapter

DEFAULT_MAX_OBJECT_BYTES = 26214400


class ObjectTooLargeError(Exception):
    """The content is larger than ``ZOGO_STORAGE_MAX_OBJECT_BYTES``. No object was written."""

    def __init__(self) -> None:
        super().__init__("payload_too_large")


def check_size(size: int, max_bytes: int) -> None:
    """Raise ``ObjectTooLargeError`` when ``size`` exceeds ``max_bytes``."""
    if size > max_bytes:
        raise ObjectTooLargeError


def put_object(
    adapter: StorageAdapter,
    ctx: RequestContext,
    relative_key: str,
    data: bytes,
    content_type: str,
    *,
    max_bytes: int,
) -> PutResult:
    """Write ``data`` through ``adapter`` only when it is within ``max_bytes`` (R13.5)."""
    check_size(len(data), max_bytes)
    return adapter.put(ctx, relative_key, data, content_type)
