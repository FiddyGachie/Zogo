"""Pass 1: central-directory inspection (R33.3, R33.4 to R33.6, R33.9). Nothing is decompressed.

Only the end-of-central-directory record and the central directory are read, through the standard
library ``zipfile``. Every failure is a ``ZipRejected`` with a reason code and no name, path or
content. The overlap, duplicate and name checks are this module's own code.
"""

from __future__ import annotations

import stat
import struct
import zipfile
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import BinaryIO

from zogo_cloud.zip.limits import ArchiveLimits, ZipRejected
from zogo_cloud.zip.names import (
    NormalisedName,
    duplicate_key,
    is_excluded,
    normalise_entry_name,
)

_EOCD_SIG = b"PK\x05\x06"
_EOCD_STRUCT = struct.Struct("<4s4H2LH")
_EOCD_MAX_TAIL = _EOCD_STRUCT.size + 0xFFFF
_ZIP64_LOCATOR_SIG = b"PK\x06\x07"
_ZIP64_LOCATOR_STRUCT = struct.Struct("<4sLQL")
_ZIP64_EOCD_SIG = b"PK\x06\x06"
_ZIP64_EOCD_STRUCT = struct.Struct("<4sQ2H2L4Q")
_LOCAL_HEADER_FIXED = 30
_FLAG_ENCRYPTED = 0x1
_FLAG_STRONG_ENCRYPTION = 0x40
_FLAG_UTF8 = 0x800
_WINDOWS_REPARSE = 0x400
_UNIX = 3
_ALLOWED_METHODS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_SPECIAL_TYPES = frozenset({stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK})
_RATIO_PLACES = Decimal("0.01")


@dataclass(frozen=True)
class ArchiveEntry:
    """One inspected entry. ``path`` is root-relative POSIX; ``index`` addresses ``infolist()``."""

    index: int
    path: str
    is_dir: bool
    excluded: str | None
    declared_size: int
    compressed_size: int


@dataclass(frozen=True)
class ArchiveInspection:
    entries: tuple[ArchiveEntry, ...]
    entry_count: int
    compressed_bytes: int
    declared_uncompressed_bytes: int
    aggregate_ratio: str
    excluded_counts: dict[str, int]
    root_stripped: bool

    def files_to_unpack(self) -> list[ArchiveEntry]:
        return [item for item in self.entries if not item.is_dir and item.excluded is None]


@dataclass(frozen=True)
class _Eocd:
    disk: int
    cd_disk: int
    entries_on_disk: int
    total_entries: int
    cd_size: int


def _archive_size(source: BinaryIO) -> int:
    return source.seek(0, 2)


def _read_eocd(source: BinaryIO, size: int) -> _Eocd:
    # Common case first: no archive comment, so the record is the last 22 bytes. Reading only
    # those keeps entry data out of pass 1 even for a tiny archive.
    if size >= _EOCD_STRUCT.size:
        source.seek(size - _EOCD_STRUCT.size)
        last = source.read(_EOCD_STRUCT.size)
        if last[:4] == _EOCD_SIG and last[-2:] == b"\x00\x00":
            return _eocd_from(source, last, size - _EOCD_STRUCT.size)
    tail_len = min(size, _EOCD_MAX_TAIL)
    source.seek(size - tail_len)
    tail = source.read(tail_len)
    at = tail.rfind(_EOCD_SIG)
    if at < 0 or len(tail) - at < _EOCD_STRUCT.size:
        raise ZipRejected("zip_not_a_zip")
    return _eocd_from(source, tail[at : at + _EOCD_STRUCT.size], size - tail_len + at)


def _eocd_from(source: BinaryIO, record: bytes, position: int) -> _Eocd:
    _sig, disk, cd_disk, on_disk, total, cd_size, _offset, _comment = _EOCD_STRUCT.unpack(record)
    if 0xFFFF in (disk, cd_disk, on_disk, total) or 0xFFFFFFFF == cd_size:
        zip64 = _read_zip64(source, position)
        if zip64 is not None:
            return zip64
    return _Eocd(disk, cd_disk, on_disk, total, cd_size)


def _read_zip64(source: BinaryIO, eocd_pos: int) -> _Eocd | None:
    if eocd_pos < _ZIP64_LOCATOR_STRUCT.size:
        return None
    source.seek(eocd_pos - _ZIP64_LOCATOR_STRUCT.size)
    raw = source.read(_ZIP64_LOCATOR_STRUCT.size)
    if len(raw) != _ZIP64_LOCATOR_STRUCT.size:
        return None
    sig, _disk, record_pos, _disks = _ZIP64_LOCATOR_STRUCT.unpack(raw)
    if sig != _ZIP64_LOCATOR_SIG or record_pos + _ZIP64_EOCD_STRUCT.size > eocd_pos:
        return None
    source.seek(record_pos)
    raw = source.read(_ZIP64_EOCD_STRUCT.size)
    if len(raw) != _ZIP64_EOCD_STRUCT.size:
        return None
    sig, _size, _made, _need, disk, cd_disk, on_disk, total, cd_size, _off = (
        _ZIP64_EOCD_STRUCT.unpack(raw)
    )
    if sig != _ZIP64_EOCD_SIG:
        return None
    return _Eocd(disk, cd_disk, on_disk, total, cd_size)


def _open_central_directory(source: BinaryIO) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(source, "r")
    except zipfile.BadZipFile as exc:
        if "multiple disks" in str(exc):
            raise ZipRejected("zip_multi_disk") from None
        raise ZipRejected("zip_truncated") from None
    except (struct.error, ValueError, OverflowError, EOFError, OSError):
        raise ZipRejected("zip_truncated") from None


def _entry_type_check(info: zipfile.ZipInfo) -> None:
    """R33.5: symlinks and special files reject the archive; permission bits are ignored."""
    if info.external_attr & _WINDOWS_REPARSE:
        raise ZipRejected("zip_entry_symlink")
    if info.create_system != _UNIX:
        return
    kind = stat.S_IFMT(info.external_attr >> 16)
    if kind == stat.S_IFLNK:
        raise ZipRejected("zip_entry_symlink")
    if kind in _SPECIAL_TYPES:
        raise ZipRejected("zip_entry_special_file")


def _declared_name(info: zipfile.ZipInfo) -> str:
    # ``filename`` is already altered by zipfile (cut at NUL, separators replaced).
    return info.orig_filename


def _header_length(info: zipfile.ZipInfo) -> int:
    codec = "utf-8" if info.flag_bits & _FLAG_UTF8 else "cp437"
    try:
        name_len = len(_declared_name(info).encode(codec))
    except UnicodeEncodeError:
        name_len = len(_declared_name(info).encode("utf-8", "replace"))
    return _LOCAL_HEADER_FIXED + name_len + len(info.extra)


def _check_overlaps(infos: list[zipfile.ZipInfo], cd_start: int) -> None:
    """R33.3: header + data ranges (central-directory values) are disjoint and end before the CD."""
    ranges = sorted(
        (info.header_offset, info.header_offset + _header_length(info) + info.compress_size)
        for info in infos
    )
    previous_end = 0
    for start, end in ranges:
        if start < previous_end:
            raise ZipRejected("zip_overlapping_entries")
        previous_end = end
    if previous_end > cd_start:
        raise ZipRejected("zip_overlapping_entries")


def _strip_root(
    names: list[tuple[NormalisedName, str | None]],
) -> str | None:
    """Return the common single top-level directory name, or ``None``."""
    root: str | None = None
    for name, excluded in names:
        if excluded is not None:
            continue
        first = name.segments[0]
        if len(name.segments) == 1 and not name.is_dir:
            return None
        if root is None:
            root = first
        elif root != first:
            return None
    return root


def _ratio_text(declared: int, archive_bytes: int) -> str:
    value = Decimal(declared) / Decimal(max(archive_bytes, 1))
    return str(value.quantize(_RATIO_PLACES, rounding=ROUND_HALF_UP))


def inspect_archive(source: BinaryIO, limits: ArchiveLimits) -> ArchiveInspection:
    """Run every pass-1 check on a seekable binary ``source`` and return the entry plan."""
    size = _archive_size(source)
    limits.check_archive_size(size)
    eocd = _read_eocd(source, size)
    if eocd.disk != 0 or eocd.cd_disk != 0 or eocd.entries_on_disk != eocd.total_entries:
        raise ZipRejected("zip_multi_disk")
    limits.check_entry_count(eocd.total_entries)
    with _open_central_directory(source) as archive:
        infos = archive.infolist()
        cd_start = archive.start_dir
    if len(infos) != eocd.total_entries:
        raise ZipRejected("zip_truncated")
    limits.check_entry_count(len(infos))
    declared_total = sum(info.file_size for info in infos)
    limits.check_declared_totals(declared_total, size)

    names: list[tuple[NormalisedName, str | None]] = []
    seen: set[str] = set()
    file_keys: set[str] = set()
    ancestor_keys: set[str] = set()
    excluded_counts = {"env_file": 0, "directory": 0}
    for info in infos:
        if info.flag_bits & (_FLAG_ENCRYPTED | _FLAG_STRONG_ENCRYPTION):
            raise ZipRejected("zip_encrypted")
        if info.compress_type not in _ALLOWED_METHODS:
            raise ZipRejected("zip_unsupported_compression")
        name = normalise_entry_name(_declared_name(info))
        _entry_type_check(info)
        limits.check_depth(len(name.segments))
        key = duplicate_key(name.path)
        parents = {
            duplicate_key("/".join(name.segments[:cut])) for cut in range(1, len(name.segments))
        }
        if key in seen or (not name.is_dir and key in ancestor_keys) or (parents & file_keys):
            raise ZipRejected("zip_duplicate_entry")
        seen.add(key)
        ancestor_keys |= parents
        if not name.is_dir:
            file_keys.add(key)
        category = is_excluded(name.segments, is_dir=name.is_dir)
        if category is not None:
            excluded_counts[category] += 1
        names.append((name, category))
    _check_overlaps(infos, cd_start)

    root = _strip_root(names)
    entries: list[ArchiveEntry] = []
    for index, (info, (name, category)) in enumerate(zip(infos, names, strict=True)):
        strip = root is not None and name.segments[0] == root
        segments = name.segments[1:] if strip else name.segments
        if not segments:
            continue  # the stripped root directory entry itself
        entries.append(
            ArchiveEntry(
                index=index,
                path="/".join(segments),
                is_dir=name.is_dir,
                excluded=category,
                declared_size=info.file_size,
                compressed_size=info.compress_size,
            )
        )
    return ArchiveInspection(
        entries=tuple(entries),
        entry_count=len(infos),
        compressed_bytes=size,
        declared_uncompressed_bytes=declared_total,
        aggregate_ratio=_ratio_text(declared_total, size),
        excluded_counts=excluded_counts,
        root_stripped=root is not None,
    )
