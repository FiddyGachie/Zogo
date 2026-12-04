"""Pass 2: write the inspected, non-excluded files into a private run directory (R33.7).

This is the only code path that creates files from an archive. It reads with ``zipfile`` only and
never calls ``extract`` or ``extractall``. Declared sizes are never trusted: the bytes actually
produced are counted per chunk and the first limit hit aborts the unpack. Every failure is a
``ZipRejected`` with a reason code and no name, path or content. ``OSError`` while creating a
path maps to ``zip_entry_unsafe_path`` (a name the platform refuses) or, for a full disk,
``zip_extracted_size_exceeded``.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import time
import zipfile
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from zogo_cloud.zip.inspect import ArchiveEntry, ArchiveInspection, inspect_archive
from zogo_cloud.zip.limits import (
    CHUNK_BYTES,
    PER_ENTRY_RATIO_MIN_OUTPUT_BYTES,
    ArchiveLimits,
    ZipRejected,
)
from zogo_cloud.zip.workdir import (
    create_run_dir,
    is_link_or_reparse,
    make_tree_read_only,
    remove_run_dir,
)

_O_BINARY: int = getattr(os, "O_BINARY", 0)
_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_CREATE_FLAGS = os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_BINARY | _O_NOFOLLOW
_UNSAFE = "zip_entry_unsafe_path"


@dataclass(frozen=True)
class UnpackResult:
    """What a successful unpack produced. ``summary`` is the ``zip_summary`` of R33.10."""

    root: Path
    files: tuple[str, ...]
    skipped_too_large: tuple[str, ...]
    summary: dict[str, object]

    @property
    def extracted_file_count(self) -> int:
        return len(self.files)


def _check_deadline(deadline: float, clock: Callable[[], float]) -> None:
    if clock() >= deadline:
        raise ZipRejected("zip_unpack_timeout")


def _ensure_directory(path: Path, run_root: Path) -> None:
    """Create one directory segment (0o700), or accept an existing real directory (R33.7 c)."""
    try:
        os.mkdir(path, stat.S_IRWXU)
    except FileExistsError:
        pass
    except OSError as exc:
        raise _map_os_error(exc) from None
    try:
        info = os.lstat(path)
    except OSError:
        raise ZipRejected(_UNSAFE) from None
    if is_link_or_reparse(path) or not stat.S_ISDIR(info.st_mode):
        raise ZipRejected(_UNSAFE)
    if not _is_inside(Path(os.path.realpath(path)), run_root):
        raise ZipRejected(_UNSAFE)


def _is_inside(real: Path, run_root: Path) -> bool:
    return real == run_root or run_root in real.parents


def _map_os_error(exc: OSError) -> ZipRejected:
    if exc.errno == errno.ENOSPC:
        return ZipRejected("zip_extracted_size_exceeded")
    return ZipRejected(_UNSAFE)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _open_target(run_root: Path, segments: list[str]) -> int:
    """Steps (a) to (d) of R33.7: build, confirm ancestry, make parents, create exclusively."""
    parent = run_root
    for segment in segments[:-1]:
        parent = parent / segment
        _ensure_directory(parent, run_root)
    if not _is_inside(Path(os.path.realpath(parent)), run_root):
        raise ZipRejected(_UNSAFE)
    target = parent / segments[-1]
    try:
        return os.open(target, _CREATE_FLAGS, stat.S_IRUSR | stat.S_IWUSR)
    except FileExistsError:
        raise ZipRejected("zip_duplicate_entry") from None
    except OSError as exc:
        raise _map_os_error(exc) from None


class _Budget:
    """Running totals of bytes actually written and files written (R33.2)."""

    def __init__(self, limits: ArchiveLimits) -> None:
        self.limits = limits
        self.total_bytes = 0
        self.files = 0

    def add_bytes(self, count: int) -> None:
        self.total_bytes += count
        if self.total_bytes > self.limits.max_repo_bytes:
            raise ZipRejected("zip_extracted_size_exceeded")

    def add_file(self) -> None:
        self.files += 1
        if self.files > self.limits.max_files:
            raise ZipRejected("zip_entry_count_exceeded")


def _stream_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    fd: int,
    budget: _Budget,
    deadline: float,
    clock: Callable[[], float],
) -> int:
    declared = info.file_size
    compressed = max(info.compress_size, 1)
    ratio_cap = budget.limits.max_ratio
    out = 0
    try:
        with archive.open(info, "r") as stream:
            while True:
                chunk = stream.read(CHUNK_BYTES)
                if not chunk:
                    break
                out += len(chunk)
                if out > declared:
                    raise ZipRejected("zip_size_mismatch")
                budget.add_bytes(len(chunk))
                _check_deadline(deadline, clock)
                if out > PER_ENTRY_RATIO_MIN_OUTPUT_BYTES and out > ratio_cap * compressed:
                    raise ZipRejected("zip_ratio_exceeded")
                _write_all(fd, chunk)
    except zipfile.BadZipFile:
        raise ZipRejected("zip_size_mismatch") from None
    except (zlib.error, EOFError):
        raise ZipRejected("zip_truncated") from None
    if out != declared:
        raise ZipRejected("zip_size_mismatch")
    return out


def _write_entry(
    archive: zipfile.ZipFile,
    entry: ArchiveEntry,
    run_root: Path,
    budget: _Budget,
    deadline: float,
    clock: Callable[[], float],
) -> None:
    info = archive.infolist()[entry.index]
    segments = entry.path.split("/")
    fd = _open_target(run_root, segments)
    try:
        _stream_entry(archive, info, fd, budget, deadline, clock)
    finally:
        os.close(fd)
    os.chmod(run_root.joinpath(*segments), stat.S_IRUSR)


def unpack_into(
    source: BinaryIO,
    inspection: ArchiveInspection,
    limits: ArchiveLimits,
    run_dir: Path,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> UnpackResult:
    """Write the files of ``inspection`` below ``run_dir`` (which must already exist).

    The caller owns ``run_dir`` and deletes it on failure; ``unpack_archive`` does that.
    """
    deadline = clock() + limits.unpack_timeout_seconds
    run_root = run_dir.resolve(strict=True)
    budget = _Budget(limits)
    written: list[str] = []
    skipped: list[str] = []
    planned = sorted(inspection.files_to_unpack(), key=lambda item: item.path)
    kept = [item for item in planned if item.declared_size <= limits.max_file_bytes]
    if len(kept) > limits.max_files:
        raise ZipRejected("zip_entry_count_exceeded")
    skipped.extend(item.path for item in planned if item.declared_size > limits.max_file_bytes)
    source.seek(0)
    try:
        archive = zipfile.ZipFile(source, "r")
    except (zipfile.BadZipFile, ValueError, OSError):
        raise ZipRejected("zip_truncated") from None
    with archive:
        for entry in kept:
            _check_deadline(deadline, clock)
            _write_entry(archive, entry, run_root, budget, deadline, clock)
            budget.add_file()
            written.append(entry.path)
    make_tree_read_only(run_root)
    summary: dict[str, object] = {
        "entry_count": inspection.entry_count,
        "extracted_file_count": len(written),
        "extracted_bytes": budget.total_bytes,
        "excluded_counts": dict(inspection.excluded_counts),
        "root_stripped": inspection.root_stripped,
        "compressed_bytes": inspection.compressed_bytes,
        "declared_uncompressed_bytes": inspection.declared_uncompressed_bytes,
        "aggregate_ratio": inspection.aggregate_ratio,
        "limits_hit": [],
    }
    return UnpackResult(
        root=run_root,
        files=tuple(written),
        skipped_too_large=tuple(skipped),
        summary=summary,
    )


def unpack_archive(
    source: BinaryIO,
    limits: ArchiveLimits,
    work_dir: Path,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> UnpackResult:
    """Inspect, then unpack into a fresh run directory below ``work_dir`` (validated by the caller).

    On any failure the run directory is deleted with the non-following delete before the
    ``ZipRejected`` propagates. On success the caller must call ``remove_run_dir(result.root)``,
    or use ``unpacked``.
    """
    inspection = inspect_archive(source, limits)
    run_dir = create_run_dir(work_dir)
    try:
        return unpack_into(source, inspection, limits, run_dir, clock=clock)
    except BaseException:
        remove_run_dir(run_dir)
        raise


@contextlib.contextmanager
def unpacked(
    source: BinaryIO,
    limits: ArchiveLimits,
    work_dir: Path,
    *,
    clock: Callable[[], float] = time.monotonic,
    on_cleanup_failed: Callable[[], None] | None = None,
) -> Iterator[UnpackResult]:
    """Unpack, yield the result, and always delete the run directory in ``finally`` (R33.12 a).

    A deletion failure calls ``on_cleanup_failed`` (the caller writes the Audit_Event
    ``cloud_zip_cleanup_failed``) and never changes the outcome of the ``with`` body.
    """
    result = unpack_archive(source, limits, work_dir, clock=clock)
    try:
        yield result
    finally:
        if not remove_run_dir(result.root) and on_cleanup_failed is not None:
            on_cleanup_failed()
