"""Archive_Limits (R33.2) and the reason-coded rejection used by every ZIP check."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zogo_cloud.settings import CloudSettings

MAX_NAME_BYTES = 1024
MAX_SEGMENT_BYTES = 255
PER_ENTRY_RATIO_MIN_OUTPUT_BYTES = 1024 * 1024
CHUNK_BYTES = 64 * 1024


class ZipRejected(ValueError):
    """Rejection of the whole archive. Carries only a stable reason code, never a name or path."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ArchiveLimits:
    max_bytes: int
    max_entries: int
    max_uncompressed_bytes: int
    max_ratio: int
    max_depth: int
    max_name_bytes: int = MAX_NAME_BYTES
    max_segment_bytes: int = MAX_SEGMENT_BYTES
    # Used by the unpacker (task 38.2); carried here so there is one limits object.
    max_files: int = 5000
    max_file_bytes: int = 1_048_576
    max_repo_bytes: int = 52_428_800
    unpack_timeout_seconds: int = 60

    @classmethod
    def from_settings(cls, settings: CloudSettings) -> ArchiveLimits:
        return cls(
            max_bytes=settings.zip_max_bytes,
            max_entries=settings.zip_max_entries,
            max_uncompressed_bytes=settings.zip_max_uncompressed_bytes,
            max_ratio=settings.zip_max_ratio,
            max_depth=settings.zip_max_depth,
            max_files=settings.max_files,
            max_file_bytes=settings.max_file_bytes,
            max_repo_bytes=settings.max_repo_bytes,
            unpack_timeout_seconds=settings.zip_unpack_timeout_seconds,
        )

    def check_archive_size(self, archive_bytes: int) -> None:
        if archive_bytes > self.max_bytes:
            raise ZipRejected("zip_too_large")

    def check_entry_count(self, count: int) -> None:
        if count > self.max_entries:
            raise ZipRejected("zip_entry_count_exceeded")

    def check_declared_totals(self, declared_bytes: int, archive_bytes: int) -> None:
        """Declared size sum, then aggregate ratio (declared bytes over archive bytes)."""
        if declared_bytes > self.max_uncompressed_bytes:
            raise ZipRejected("zip_uncompressed_size_exceeded")
        if declared_bytes > self.max_ratio * max(archive_bytes, 1):
            raise ZipRejected("zip_ratio_exceeded")

    def check_depth(self, segment_count: int) -> None:
        if segment_count > self.max_depth:
            raise ZipRejected("zip_depth_exceeded")
