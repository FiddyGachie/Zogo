"""Storage_Adapter protocol, key construction and validation (Requirement 13).

Callers pass only a ``relative_key``. The full key is always built from the Request_Context as
``{app_id}/{tenant_id}/{relative_key}``, so a request cannot name another tenant's or app's prefix.
A missing object, including one that exists under another tenant's prefix, raises
``platform_core.repositories.errors.NotFound``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from platform_core.request_context import RequestContext

MAX_RELATIVE_KEY_BYTES = 512
MIN_SIGNED_URL_SECONDS = 1
MAX_SIGNED_URL_SECONDS = 900


class InvalidStorageKeyError(ValueError):
    """The ``relative_key`` is not acceptable (R13.3). The message never echoes the key."""

    def __init__(self) -> None:
        super().__init__("invalid_storage_key")


class StorageUnavailable(Exception):  # noqa: N818 - the design names this exception
    """The storage endpoint is unreachable, returned 5xx, or rejected the credentials (R13.10).

    The message is fixed and carries no endpoint URL, bucket, key or credential.
    """

    def __init__(self) -> None:
        super().__init__("storage_unavailable")


@dataclass(frozen=True)
class PutResult:
    """Outcome of ``put``: the full key, SHA-256 hex digest of the bytes, and byte length."""

    key: str
    sha256: str
    size: int


class StorageAdapter(Protocol):
    """Tenant- and app-scoped object storage. All methods are synchronous."""

    def put(
        self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str
    ) -> PutResult: ...

    def get(self, ctx: RequestContext, relative_key: str) -> bytes: ...

    def delete(self, ctx: RequestContext, relative_key: str) -> None: ...

    def signed_url(
        self,
        ctx: RequestContext,
        relative_key: str,
        method: Literal["GET", "PUT"],
        expires_seconds: int,
    ) -> str: ...


def validate_relative_key(relative_key: str) -> str:
    """Return ``relative_key`` unchanged or raise ``InvalidStorageKeyError`` (R13.3).

    Rejects an empty key, ``..`` anywhere, a leading ``/``, a backslash, NUL, and a key longer
    than 512 bytes in UTF-8 (or one that cannot be encoded as UTF-8).
    """
    if not isinstance(relative_key, str) or not relative_key:
        raise InvalidStorageKeyError
    if ".." in relative_key or relative_key.startswith("/"):
        raise InvalidStorageKeyError
    if "\\" in relative_key or "\x00" in relative_key:
        raise InvalidStorageKeyError
    try:
        encoded = relative_key.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidStorageKeyError from None
    if len(encoded) > MAX_RELATIVE_KEY_BYTES:
        raise InvalidStorageKeyError
    return relative_key


def build_key(ctx: RequestContext, relative_key: str) -> str:
    """Return ``{app_id}/{tenant_id}/{relative_key}`` after validating ``relative_key`` (R13.2).

    Raises ``ValueError`` when the context has no ``app_id`` (storage is app-scoped only).
    """
    validate_relative_key(relative_key)
    if ctx.app_id is None:
        raise ValueError("storage requires an app-scoped request context")
    return f"{ctx.app_id}/{ctx.tenant_id}/{relative_key}"


def validate_expires_seconds(expires_seconds: int) -> int:
    """Return ``expires_seconds`` if it is an ``int`` from 1 to 900, else raise ``ValueError``."""
    if (
        isinstance(expires_seconds, bool)
        or not isinstance(expires_seconds, int)
        or not MIN_SIGNED_URL_SECONDS <= expires_seconds <= MAX_SIGNED_URL_SECONDS
    ):
        raise ValueError("expires_seconds must be an integer from 1 to 900")
    return expires_seconds
