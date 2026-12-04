"""Hand-built hostile ZIP archives and file-system instrumentation (cloud-security task 38.3).

Every archive of Requirement 33 criterion 14 is generated here while the test runs: nothing is
committed as a binary and no real malware is used. ``zipfile`` refuses to write most of these
(lying sizes, wrong CRC, encryption flag, overlapping entries, absolute or control-character
names, symlink attributes, a multi-disk marker), so the local file headers, central-directory
records and end-of-central-directory records are packed here with ``struct``.

Large bombs are kept small enough for CI: a 32 MiB deflate stream of zeros stands in for the
1 GiB one (about 32 KiB on disk, ratio about 1000), and the 1 GiB figure appears only as a
*declared* size in a hand-written central-directory record.

Nothing here imports the code under test; the tests do.
"""

from __future__ import annotations

import builtins
import bz2
import dataclasses
import io
import os
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

STORED = 0
DEFLATED = 8
BZIP2 = 12

FLAG_ENCRYPTED = 0x1
FLAG_UTF8 = 0x800

UNIX = 3
S_IFLNK = 0o120000
S_IFCHR = 0o020000
S_IFREG = 0o100000
WINDOWS_REPARSE = 0x400
DOS_DIRECTORY = 0x10

MIB = 1024 * 1024

_LOCAL_SIG = b"PK\x03\x04"
_CENTRAL_SIG = b"PK\x01\x02"
_EOCD_SIG = b"PK\x05\x06"
_LOCAL = struct.Struct("<4s5H3L2H")
_CENTRAL = struct.Struct("<4s6H3L5H2L")
_EOCD = struct.Struct("<4s4H2LH")
_ZIP64_EOCD = struct.Struct("<4sQ2H2L4Q")
_ZIP64_LOCATOR = struct.Struct("<4sLQL")


# --- raw archive writer --------------------------------------------------------------------------


@dataclass(frozen=True)
class RawEntry:
    """One entry exactly as it will be written. ``stored`` is the byte string after the header."""

    name: str | bytes
    stored: bytes
    method: int = STORED
    crc: int = 0
    file_size: int = 0
    compress_size: int | None = None  # None: len(stored); set to lie in both headers
    flags: int = 0
    create_system: int = UNIX
    external_attr: int = 0
    header_offset: int | None = None  # central-directory offset override
    write_local: bool = True  # False: no local header (the record points at another entry's)
    excluded: bool = False  # test bookkeeping: its data must never be read


@dataclass(frozen=True)
class BuiltEntry:
    label: str
    data_start: int
    data_end: int
    excluded: bool


@dataclass(frozen=True)
class BuiltZip:
    data: bytes
    entries: tuple[BuiltEntry, ...]
    cd_offset: int
    eocd_offset: int

    @property
    def excluded_ranges(self) -> tuple[tuple[int, int], ...]:
        return tuple((e.data_start, e.data_end) for e in self.entries if e.excluded and e.data_end)

    def range_of(self, label: str) -> tuple[int, int]:
        for entry in self.entries:
            if entry.label == label:
                return entry.data_start, entry.data_end
        raise KeyError(label)


def raw_deflate(content: bytes, level: int = 9) -> bytes:
    compressor = zlib.compressobj(level, zlib.DEFLATED, -15)
    return compressor.compress(content) + compressor.flush()


def deflate_zeros(count: int, level: int = 9) -> bytes:
    """Raw deflate of ``count`` zero bytes, produced in 1 MiB steps (never holds ``count``)."""
    compressor = zlib.compressobj(level, zlib.DEFLATED, -15)
    block = bytes(MIB)
    out = bytearray()
    remaining = count
    while remaining > 0:
        step = min(remaining, MIB)
        out += compressor.compress(block[:step])
        remaining -= step
    out += compressor.flush()
    return bytes(out)


def stored_entry(name: str | bytes, content: bytes, **overrides: Any) -> RawEntry:
    entry = RawEntry(name, content, STORED, zlib.crc32(content), len(content))
    return dataclasses.replace(entry, **overrides)


def deflated_entry(name: str | bytes, content: bytes, **overrides: Any) -> RawEntry:
    packed = raw_deflate(content)
    entry = RawEntry(name, packed, DEFLATED, zlib.crc32(content), len(content))
    return dataclasses.replace(entry, **overrides)


def directory_entry(name: str) -> RawEntry:
    return stored_entry(name, b"", external_attr=(S_IFREG | 0o755) << 16 | DOS_DIRECTORY)


def _encode_name(name: str | bytes) -> tuple[bytes, int]:
    if isinstance(name, bytes):
        return name, 0
    if name.isascii():
        return name.encode("ascii"), 0
    return name.encode("utf-8"), FLAG_UTF8


def _label(name: str | bytes) -> str:
    return name.decode("latin-1") if isinstance(name, bytes) else name


def build_raw_zip(
    entries: list[RawEntry],
    *,
    comment: bytes = b"",
    zip64: bool = False,
    disk: int = 0,
    cd_disk: int = 0,
) -> BuiltZip:
    """Pack ``entries`` as local headers + data, a central directory and an end record."""
    if len(comment) > 0xFFFF:
        raise ValueError("an archive comment is at most 65535 bytes")
    out = bytearray()
    placed: list[tuple[RawEntry, int | None, bytes, int]] = []
    meta: list[BuiltEntry] = []
    for entry in entries:
        name_bytes, name_flag = _encode_name(entry.name)
        flags = entry.flags | name_flag
        comp = len(entry.stored) if entry.compress_size is None else entry.compress_size
        offset: int | None = None
        data_start = data_end = 0
        if entry.write_local:
            offset = len(out)
            out += _LOCAL.pack(
                _LOCAL_SIG,
                20,
                flags,
                entry.method,
                0,
                0x21,
                entry.crc,
                comp,
                entry.file_size,
                len(name_bytes),
                0,
            )
            out += name_bytes
            data_start = len(out)
            out += entry.stored
            data_end = len(out)
        placed.append((entry, offset, name_bytes, flags))
        meta.append(BuiltEntry(_label(entry.name), data_start, data_end, entry.excluded))
    cd_offset = len(out)
    for entry, offset, name_bytes, flags in placed:
        record_offset = entry.header_offset if entry.header_offset is not None else offset
        if record_offset is None:
            raise ValueError("an entry without a local header needs header_offset")
        comp = len(entry.stored) if entry.compress_size is None else entry.compress_size
        out += _CENTRAL.pack(
            _CENTRAL_SIG,
            (entry.create_system << 8) | 20,
            20,
            flags,
            entry.method,
            0,
            0x21,
            entry.crc,
            comp,
            entry.file_size,
            len(name_bytes),
            0,
            0,
            0,
            0,
            entry.external_attr,
            record_offset,
        )
        out += name_bytes
    cd_size = len(out) - cd_offset
    count = len(entries)
    if zip64:
        zip64_at = len(out)
        out += _ZIP64_EOCD.pack(b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, cd_size, cd_offset)
        out += _ZIP64_LOCATOR.pack(b"PK\x06\x07", 0, zip64_at, 1)
        eocd_offset = len(out)
        out += _EOCD.pack(
            _EOCD_SIG, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, len(comment)
        )
    else:
        eocd_offset = len(out)
        out += _EOCD.pack(_EOCD_SIG, disk, cd_disk, count, count, cd_size, cd_offset, len(comment))
    out += comment
    return BuiltZip(bytes(out), tuple(meta), cd_offset, eocd_offset)


def truncate_central_directory(built: BuiltZip, keep_bytes: int) -> bytes:
    """Cut bytes out of the middle of the central directory but keep the end record."""
    return built.data[: built.cd_offset + keep_bytes] + built.data[built.eocd_offset :]


def cut_before_end_record(built: BuiltZip, keep_bytes: int) -> bytes:
    """Drop the end record and part of the central directory (a download cut short)."""
    return built.data[: built.cd_offset + keep_bytes]


# --- the Requirement 33 criterion 14 catalogue ---------------------------------------------------

CRITERION_14_ITEMS: tuple[str, ...] = (
    "traversal",  # ../evil.txt
    "nested_traversal",  # a/../../evil.txt
    "absolute",  # /abs.txt
    "drive_letter",  # C:\abs.txt
    "unc",  # \\server\share\x
    "backslash_traversal",  # a\..\..\x
    "nul",  # a name with NUL
    "trailing_dot",
    "reserved_device",  # CON.txt
    "alternate_stream",  # file.txt:stream
    "symlink",
    "char_device",
    "duplicate",
    "case_collision",
    "encrypted",
    "bzip2",
    "declared_small_inflates_big",  # declared 1 byte, inflates to 10 MiB
    "declared_big_inflates_small",  # declared 10 MiB, inflates to 1 byte
    "bad_crc",
    "ratio_bomb",  # 1 GiB sparse deflate stream (scaled, plus a 1 GiB declared size)
    "nested_zip",
    "many_entries",  # 100000 empty entries
    "deep_path",  # 100 segments
    "long_name",  # 2000 bytes
    "overlap",  # quine-style overlapping local-header ranges
    "multi_disk",
    "truncated_central_directory",
    "comment_65535",
    "env",
    "env_production",
    "nested_env_local",
    "node_modules",
    "git_config",
    "empty_archive",
    "single_top_directory",
    "two_top_directories",
)


@dataclass(frozen=True)
class MaliciousCase:
    """One generated archive and what the unpacker must do with it."""

    case_id: str
    items: tuple[str, ...]
    build: Callable[[], BuiltZip | bytes]
    expected_code: str | None  # None: the archive unpacks
    limits: dict[str, int] = field(default_factory=dict)
    expected_files: tuple[str, ...] = ()
    root_stripped: bool | None = None
    must_read: tuple[str, ...] = ()  # labels whose data the unpacker is expected to read
    max_bytes_written: int | None = None  # bound on bytes written to disk before the failure
    forbid_zipfile_parse: bool = False  # the rejection must come before the central directory


def _single(name: str | bytes, content: bytes = b"x") -> Callable[[], BuiltZip | bytes]:
    return lambda: build_raw_zip([stored_entry(name, content)])


def _name_case(case_id: str, item: str, name: str | bytes) -> MaliciousCase:
    return MaliciousCase(case_id, (item,), _single(name), "zip_entry_unsafe_path")


def _unix_attr(kind: int) -> int:
    return (kind | 0o644) << 16


def _build_inflates_to_ten_mib() -> BuiltZip:
    packed = deflate_zeros(10 * MIB)
    entry = RawEntry("a.bin", packed, DEFLATED, zlib.crc32(bytes(MIB)), 1)
    return build_raw_zip([entry])


def _build_declared_ten_mib_inflates_to_one() -> BuiltZip:
    packed = raw_deflate(b"A")
    entry = RawEntry("a.bin", packed, DEFLATED, zlib.crc32(b"A"), 10 * MIB)
    return build_raw_zip([entry])


def _build_bad_crc() -> BuiltZip:
    content = b"payload " * 20
    return build_raw_zip([stored_entry("a.txt", content, crc=zlib.crc32(content) ^ 0xDEADBEEF)])


def _build_ratio_bomb_aggregate() -> BuiltZip:
    size = 32 * MIB
    packed = deflate_zeros(size)
    return build_raw_zip([RawEntry("zeros.bin", packed, DEFLATED, 0, size)])


def _build_ratio_bomb_per_entry() -> BuiltZip:
    # The pass-1 aggregate ratio passes because an excluded, never-read padding entry makes the
    # archive large; only the per-entry ratio while streaming can catch the 3 MiB of zeros.
    padding = (bytes(range(256)) * 8192)[: 2 * MIB]
    size = 3 * MIB
    zeros = RawEntry("zeros.bin", deflate_zeros(size), DEFLATED, 0, size)
    return build_raw_zip([stored_entry("node_modules/pad.bin", padding, excluded=True), zeros])


def _build_declared_one_gib() -> BuiltZip:
    packed = raw_deflate(b"x")
    return build_raw_zip([RawEntry("sparse.bin", packed, DEFLATED, zlib.crc32(b"x"), 1 << 30)])


def _build_nested_zip() -> BuiltZip:
    inner_bomb = build_raw_zip(
        [RawEntry("zeros.bin", deflate_zeros(16 * MIB), DEFLATED, 0, 16 * MIB)]
    )
    inner = build_raw_zip(
        [
            stored_entry("README.txt", b"inner"),
            stored_entry("nested.zip", inner_bomb.data),
        ]
    )
    return build_raw_zip([stored_entry("inner.zip", inner.data)])


def _build_many_empty_entries() -> BuiltZip:
    return build_raw_zip(
        [stored_entry(f"e{index}", b"") for index in range(100_000)],
        zip64=True,
    )


def _build_overlap_quine() -> BuiltZip:
    first = stored_entry("a.txt", b"x" * 40)
    rest = [
        stored_entry(f"{chr(ord('b') + index)}.txt", b"x" * 40, write_local=False, header_offset=0)
        for index in range(10)
    ]
    return build_raw_zip([first, *rest])


def _two_files() -> BuiltZip:
    return build_raw_zip([stored_entry("a.txt", b"one"), stored_entry("b.txt", b"two")])


def _build_truncated_central_directory() -> bytes:
    built = _two_files()
    return truncate_central_directory(built, 60)


def _build_cut_central_directory() -> bytes:
    built = _two_files()
    return cut_before_end_record(built, 60)


def _build_comment_65535() -> BuiltZip:
    comment = (b"zogo-comment-" * 6000)[:65535]
    return build_raw_zip([stored_entry("a.txt", b"hello")], comment=comment)


ENV_MARKER = b"ZOGO-SECRET-MARKER-" * 4


def _build_excluded_entries() -> BuiltZip:
    return build_raw_zip(
        [
            stored_entry("proj/src/app.py", b"print('ok')\n"),
            stored_entry("proj/README.md", b"readme\n"),
            stored_entry("proj/.env", ENV_MARKER, excluded=True),
            stored_entry("proj/.env.production", ENV_MARKER, excluded=True),
            stored_entry("proj/config/.env.local", ENV_MARKER, excluded=True),
            stored_entry("proj/node_modules/x/package.json", ENV_MARKER, excluded=True),
            stored_entry("proj/.git/config", ENV_MARKER, excluded=True),
        ]
    )


def _build_single_top() -> BuiltZip:
    return build_raw_zip(
        [
            directory_entry("proj/"),
            stored_entry("proj/a.txt", b"a"),
            stored_entry("proj/sub/b.txt", b"b"),
        ]
    )


def _build_two_top() -> BuiltZip:
    return build_raw_zip([stored_entry("a/x.txt", b"x"), stored_entry("b/y.txt", b"y")])


def _build_bzip2() -> BuiltZip:
    content = b"bzip2 content " * 10
    entry = RawEntry("a.txt", bz2.compress(content), BZIP2, zlib.crc32(content), len(content))
    return build_raw_zip([entry])


MALICIOUS_CASES: tuple[MaliciousCase, ...] = (
    _name_case("name_traversal", "traversal", "../evil.txt"),
    _name_case("name_nested_traversal", "nested_traversal", "a/../../evil.txt"),
    _name_case("name_absolute", "absolute", "/abs.txt"),
    _name_case("name_drive_letter", "drive_letter", "C:\\abs.txt"),
    _name_case("name_unc", "unc", "\\\\server\\share\\x"),
    _name_case("name_backslash_traversal", "backslash_traversal", "a\\..\\..\\x"),
    _name_case("name_nul", "nul", "evil\x00.txt"),
    _name_case("name_trailing_dot", "trailing_dot", "dir/name."),
    _name_case("name_reserved_device", "reserved_device", "CON.txt"),
    _name_case("name_alternate_stream", "alternate_stream", "file.txt:stream"),
    _name_case("name_control_character", "nul", "a\x1fb.txt"),
    _name_case("name_delete_character", "nul", "a\x7fb.txt"),
    _name_case("name_trailing_space", "trailing_dot", "dir/name "),
    MaliciousCase(
        "symlink_unix",
        ("symlink",),
        lambda: build_raw_zip(
            [stored_entry("link", b"/etc/passwd", external_attr=_unix_attr(S_IFLNK))]
        ),
        "zip_entry_symlink",
    ),
    MaliciousCase(
        "symlink_windows_reparse",
        ("symlink",),
        lambda: build_raw_zip(
            [stored_entry("link", b"", external_attr=WINDOWS_REPARSE, create_system=0)]
        ),
        "zip_entry_symlink",
    ),
    MaliciousCase(
        "char_device",
        ("char_device",),
        lambda: build_raw_zip([stored_entry("dev", b"", external_attr=_unix_attr(S_IFCHR))]),
        "zip_entry_special_file",
    ),
    MaliciousCase(
        "duplicate_name",
        ("duplicate",),
        lambda: build_raw_zip([stored_entry("a.txt", b"1"), stored_entry("a.txt", b"2")]),
        "zip_duplicate_entry",
    ),
    MaliciousCase(
        "case_collision",
        ("case_collision",),
        lambda: build_raw_zip([stored_entry("Readme.md", b"1"), stored_entry("README.MD", b"2")]),
        "zip_duplicate_entry",
    ),
    MaliciousCase(
        "encrypted",
        ("encrypted",),
        lambda: build_raw_zip([stored_entry("a.txt", b"ciphertext", flags=FLAG_ENCRYPTED)]),
        "zip_encrypted",
    ),
    MaliciousCase("bzip2", ("bzip2",), _build_bzip2, "zip_unsupported_compression"),
    MaliciousCase(
        "declared_1_byte_inflates_10_mib",
        ("declared_small_inflates_big",),
        _build_inflates_to_ten_mib,
        "zip_size_mismatch",
        max_bytes_written=1,
    ),
    MaliciousCase(
        "declared_10_mib_inflates_1_byte",
        ("declared_big_inflates_small",),
        _build_declared_ten_mib_inflates_to_one,
        "zip_size_mismatch",
        limits={"max_ratio": 10_000_000, "max_file_bytes": 20 * MIB},
    ),
    MaliciousCase(
        "declared_10_mib_default_limits",
        ("declared_big_inflates_small",),
        _build_declared_ten_mib_inflates_to_one,
        "zip_ratio_exceeded",
    ),
    MaliciousCase("bad_crc", ("bad_crc",), _build_bad_crc, "zip_size_mismatch"),
    MaliciousCase(
        "ratio_bomb_aggregate",
        ("ratio_bomb",),
        _build_ratio_bomb_aggregate,
        "zip_ratio_exceeded",
        limits={"max_uncompressed_bytes": 100 * MIB},
    ),
    MaliciousCase(
        "ratio_bomb_per_entry",
        ("ratio_bomb",),
        _build_ratio_bomb_per_entry,
        "zip_ratio_exceeded",
        limits={"max_file_bytes": 5 * MIB},
        max_bytes_written=2 * MIB,
    ),
    MaliciousCase(
        "ratio_bomb_declared_1_gib_uncompressed_limit",
        ("ratio_bomb",),
        _build_declared_one_gib,
        "zip_uncompressed_size_exceeded",
    ),
    MaliciousCase(
        "ratio_bomb_declared_1_gib_ratio",
        ("ratio_bomb",),
        _build_declared_one_gib,
        "zip_ratio_exceeded",
        limits={"max_uncompressed_bytes": 2 << 30},
    ),
    MaliciousCase(
        "nested_zip_is_stored_never_opened",
        ("nested_zip",),
        _build_nested_zip,
        None,
        expected_files=("inner.zip",),
        root_stripped=False,
        must_read=("inner.zip",),
    ),
    MaliciousCase(
        "many_empty_entries",
        ("many_entries",),
        _build_many_empty_entries,
        "zip_entry_count_exceeded",
        limits={"max_entries": 20_000, "max_bytes": 26_214_400},
        forbid_zipfile_parse=True,
    ),
    MaliciousCase(
        "deep_path_100_segments",
        ("deep_path",),
        _single("/".join(["d"] * 100) + "/f.txt"),
        "zip_depth_exceeded",
    ),
    MaliciousCase("long_name_2000_bytes", ("long_name",), _single("a" * 2000), "zip_name_too_long"),
    MaliciousCase(
        "long_name_many_short_segments",
        ("long_name",),
        _single("/".join(["s" * 99] * 20)),
        "zip_name_too_long",
    ),
    MaliciousCase(
        "overlapping_local_headers_quine",
        ("overlap",),
        _build_overlap_quine,
        "zip_overlapping_entries",
    ),
    MaliciousCase(
        "multi_disk_marker",
        ("multi_disk",),
        lambda: build_raw_zip([stored_entry("a.txt", b"1")], disk=1, cd_disk=1),
        "zip_multi_disk",
    ),
    MaliciousCase(
        "truncated_central_directory",
        ("truncated_central_directory",),
        _build_truncated_central_directory,
        "zip_truncated",
    ),
    MaliciousCase(
        "central_directory_cut_without_end_record",
        ("truncated_central_directory",),
        _build_cut_central_directory,
        "zip_not_a_zip",
    ),
    MaliciousCase(
        "comment_of_65535_bytes",
        ("comment_65535",),
        _build_comment_65535,
        None,
        expected_files=("a.txt",),
        root_stripped=False,
    ),
    MaliciousCase(
        "excluded_entries_never_read",
        ("env", "env_production", "nested_env_local", "node_modules", "git_config"),
        _build_excluded_entries,
        None,
        expected_files=("README.md", "src/app.py"),
        root_stripped=True,
        must_read=("proj/src/app.py", "proj/README.md"),
    ),
    MaliciousCase(
        "empty_archive",
        ("empty_archive",),
        lambda: build_raw_zip([]),
        None,
        expected_files=(),
        root_stripped=False,
    ),
    MaliciousCase(
        "single_top_directory",
        ("single_top_directory",),
        _build_single_top,
        None,
        expected_files=("a.txt", "sub/b.txt"),
        root_stripped=True,
    ),
    MaliciousCase(
        "two_top_directories",
        ("two_top_directories",),
        _build_two_top,
        None,
        expected_files=("a/x.txt", "b/y.txt"),
        root_stripped=False,
    ),
)


# --- instrumentation -----------------------------------------------------------------------------


class CountingReader(io.RawIOBase):
    """Unbuffered read-only wrapper that records the byte range of every read (R33.9)."""

    def __init__(self, raw: io.FileIO) -> None:
        super().__init__()
        self._raw = raw
        self.reads: list[tuple[int, int]] = []

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        return self._raw.seek(offset, whence)

    def tell(self) -> int:
        return self._raw.tell()

    def readinto(self, buffer: Any) -> int:
        start = self._raw.tell()
        count = self._raw.readinto(buffer) or 0
        if count:
            self.reads.append((start, start + count))
        return count

    def close(self) -> None:
        self._raw.close()
        super().close()

    def touched(self, start: int, end: int) -> bool:
        """True when any recorded read overlaps ``[start, end)``."""
        return any(low < end and start < high for low, high in self.reads)


class FsRecorder:
    """Counting wrappers on ``builtins.open``, ``os.open``, ``os.write`` and ``os.close``.

    Install with ``record(monkeypatch)``. Only descriptors returned by a recorded ``os.open`` with
    ``O_CREAT`` count toward ``bytes_written``, so unrelated writers never skew the figure.
    """

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.created: list[str] = []
        self.bytes_written = 0
        self._created_fds: set[int] = set()

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_open = builtins.open
        real_os_open = os.open
        real_write = os.write
        real_close = os.close

        def spy_open(file: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(file, (str, bytes, os.PathLike)):
                self.opened.append(os.fsdecode(file))
            return real_open(file, *args, **kwargs)

        def spy_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            descriptor = real_os_open(path, flags, *args, **kwargs)
            self.opened.append(os.fsdecode(path))
            if flags & os.O_CREAT:
                self.created.append(os.fsdecode(path))
                self._created_fds.add(descriptor)
            return descriptor

        def spy_write(fd: int, data: Any) -> int:
            count = real_write(fd, data)
            if fd in self._created_fds:
                self.bytes_written += count
            return count

        def spy_close(fd: int) -> None:
            self._created_fds.discard(fd)
            real_close(fd)

        monkeypatch.setattr(builtins, "open", spy_open)
        monkeypatch.setattr(os, "open", spy_os_open)
        monkeypatch.setattr(os, "write", spy_write)
        monkeypatch.setattr(os, "close", spy_close)


def snapshot_tree(root: Path) -> dict[str, tuple[str, int, int]]:
    """Name, kind, size and mtime of every entry below ``root``; links are listed, not followed.

    Directory modification times are left out on purpose: creating and deleting the run directory
    legitimately touches the work directory. Everything else must be identical afterwards.
    """
    result: dict[str, tuple[str, int, int]] = {}
    for current, directories, files in os.walk(root, followlinks=False):
        for name in [*directories, *files]:
            full = os.path.join(current, name)
            info = os.lstat(full)
            relative = os.path.relpath(full, root).replace(os.sep, "/")
            if os.path.islink(full) or os.path.isjunction(full):
                result[relative] = ("link", 0, 0)
            elif os.path.isdir(full):
                result[relative] = ("dir", 0, 0)
            else:
                result[relative] = ("file", info.st_size, info.st_mtime_ns)
    return result
