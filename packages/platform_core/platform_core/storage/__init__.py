"""Object storage adapter (Requirement 13) and key rules (Requirements 9.6, 13.2, 13.3)."""

from platform_core.storage.adapter import (
    MAX_RELATIVE_KEY_BYTES,
    MAX_SIGNED_URL_SECONDS,
    MIN_SIGNED_URL_SECONDS,
    InvalidStorageKeyError,
    PutResult,
    StorageAdapter,
    StorageUnavailable,
    build_key,
    validate_expires_seconds,
    validate_relative_key,
)
from platform_core.storage.memory import InMemoryStorageAdapter
from platform_core.storage.s3 import S3StorageAdapter
from platform_core.storage.service import (
    DEFAULT_MAX_OBJECT_BYTES,
    ObjectTooLargeError,
    check_size,
    put_object,
)

__all__ = [
    "DEFAULT_MAX_OBJECT_BYTES",
    "MAX_RELATIVE_KEY_BYTES",
    "ObjectTooLargeError",
    "check_size",
    "put_object",
    "MAX_SIGNED_URL_SECONDS",
    "MIN_SIGNED_URL_SECONDS",
    "InMemoryStorageAdapter",
    "InvalidStorageKeyError",
    "PutResult",
    "S3StorageAdapter",
    "StorageAdapter",
    "StorageUnavailable",
    "build_key",
    "validate_expires_seconds",
    "validate_relative_key",
]
