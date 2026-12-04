"""Unit tests for zip/names.py, zip/limits.py and zip/inspect.py (task 38.1).

Archives are generated in the test (nothing committed). The exhaustive malicious suite is task 38.3.
"""

from __future__ import annotations

import base64
import io
import stat
import struct
import zipfile
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from zogo_cloud import exclusions
from zogo_cloud.providers import local_checkout as lc
from zogo_cloud.settings import load_cloud_settings
from zogo_cloud.zip.inspect import inspect_archive
from zogo_cloud.zip.limits import ArchiveLimits, ZipRejected
from zogo_cloud.zip.names import duplicate_key, is_excluded, normalise_entry_name

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")


def _limits(**updates: int) -> ArchiveLimits:
    base: dict[str, int] = {
        "max_bytes": 10_000_000,
        "max_entries": 1000,
        "max_uncompressed_bytes": 100_000_000,
        "max_ratio": 100,
        "max_depth": 24,
    }
    base.update(updates)
    return ArchiveLimits(**base)


def _build(
    entries: Sequence[tuple[str, bytes]],
    *,
    method: int = zipfile.ZIP_STORED,
    attrs: dict[str, int] | None = None,
) -> bytes:
    """Entries are (name, data); a trailing ``/`` makes a directory. ``attrs``: external_attr."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.compress_type = method
            if attrs and name in attrs:
                info.external_attr = attrs[name]
            archive.writestr(info, data)
    return buffer.getvalue()


def _inspect(data: bytes, limits: ArchiveLimits | None = None) -> Any:
    return inspect_archive(io.BytesIO(data), limits or _limits())


def _code(data: bytes, limits: ArchiveLimits | None = None) -> str:
    with pytest.raises(ZipRejected) as caught:
        _inspect(data, limits)
    return caught.value.code


def _rename(data: bytes, placeholder: str, real: str) -> bytes:
    """Replace a same-length placeholder in local and central headers (zipfile cannot write it)."""
    old, new = placeholder.encode("utf-8"), real.encode("utf-8")
    assert len(old) == len(new)
    assert old in data
    return data.replace(old, new)


def _central_offsets(data: bytes) -> list[int]:
    offsets: list[int] = []
    at = data.find(b"PK\x01\x02")
    while at >= 0:
        offsets.append(at)
        at = data.find(b"PK\x01\x02", at + 4)
    return offsets


def _patch(data: bytes, entry: int, field_offset: int, packed: bytes) -> bytes:
    at = _central_offsets(data)[entry] + field_offset
    return data[:at] + packed + data[at + len(packed) :]


# ---- names --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "./",
        "/abs.txt",
        "//server/share/x",
        "\\\\server\\share\\x",
        "C:\\abs.txt",
        "c:rel.txt",
        "../evil.txt",
        "a/../../evil.txt",
        "a\\..\\..\\x",
        "a/b/..",
        "a\x00b",
        "a\x1fb",
        "a\x7fb",
        "trailing./x",
        "x/name.",
        "x/name ",
        "CON.txt",
        "a/nul",
        "a/com1.tar.gz",
        "LPT9",
        "file.txt:stream",
        "dir/::$DATA",
        "a\ud800b",
        "a／..／x",
    ],
)
def test_unsafe_names_are_rejected(raw: str) -> None:
    with pytest.raises(ZipRejected) as caught:
        normalise_entry_name(raw)
    assert caught.value.code == "zip_entry_unsafe_path"
    assert str(caught.value) == "zip_entry_unsafe_path"


@pytest.mark.parametrize(
    ("raw", "path", "is_dir"),
    [
        ("a/b.txt", "a/b.txt", False),
        ("./a//b/./c.txt", "a/b/c.txt", False),
        ("a\\b\\c.txt", "a/b/c.txt", False),
        ("dir/", "dir", True),
        ("dir\\", "dir", True),
        ("console/x", "console/x", False),
        ("e\u0301.txt", "\u00e9.txt", False),
    ],
)
def test_names_are_normalised(raw: str, path: str, is_dir: bool) -> None:
    name = normalise_entry_name(raw)
    assert (name.path, name.is_dir) == (path, is_dir)


def test_name_length_rules() -> None:
    assert normalise_entry_name("a" * 255).path == "a" * 255
    for raw in ("a" * 256, "/".join(["a" * 200] * 6)):
        with pytest.raises(ZipRejected) as caught:
            normalise_entry_name(raw)
        assert caught.value.code == "zip_name_too_long"


def test_duplicate_key_is_case_and_unicode_insensitive() -> None:
    assert duplicate_key("A/Readme") == duplicate_key("a/README")
    assert duplicate_key("e\u0301") == duplicate_key("\u00c9")


def test_exclusion_rules_are_shared_with_local_checkout() -> None:
    assert lc.exclusion_category is exclusions.exclusion_category
    assert lc.unsafe_segment is exclusions.unsafe_segment
    assert lc.EXCLUDED_DIRECTORY_NAMES is exclusions.EXCLUDED_DIRECTORY_NAMES
    assert is_excluded((".ENV",), is_dir=False) == "env_file"
    assert is_excluded(("config", ".env.local"), is_dir=False) == "env_file"
    assert is_excluded(("node_modules", "x", "package.json"), is_dir=False) == "directory"
    assert is_excluded((".git",), is_dir=True) == "directory"
    assert is_excluded(("build",), is_dir=False) is None
    assert is_excluded(("src", "app.py"), is_dir=False) is None


# ---- limits -------------------------------------------------------------------------------------


def test_limits_come_from_settings() -> None:
    settings = load_cloud_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_CLOUD_ZIP_MAX_ENTRIES": "50",
            "ZOGO_CLOUD_ZIP_MAX_RATIO": "7",
            "ZOGO_CLOUD_ZIP_MAX_DEPTH": "9",
        }
    )
    limits = ArchiveLimits.from_settings(settings)
    assert (limits.max_entries, limits.max_ratio, limits.max_depth) == (50, 7, 9)
    assert limits.max_bytes == settings.zip_max_bytes
    assert limits.max_uncompressed_bytes == settings.zip_max_uncompressed_bytes
    assert (limits.max_name_bytes, limits.max_segment_bytes) == (1024, 255)
    assert limits.max_repo_bytes == settings.max_repo_bytes


def test_limit_boundaries() -> None:
    limits = _limits(max_bytes=10, max_entries=3, max_uncompressed_bytes=100, max_ratio=2)
    limits.check_archive_size(10)
    limits.check_entry_count(3)
    limits.check_declared_totals(20, 10)
    limits.check_depth(24)
    cases: list[tuple[Callable[[], None], str]] = [
        (lambda: limits.check_archive_size(11), "zip_too_large"),
        (lambda: limits.check_entry_count(4), "zip_entry_count_exceeded"),
        (lambda: limits.check_declared_totals(101, 100), "zip_uncompressed_size_exceeded"),
        (lambda: limits.check_declared_totals(21, 10), "zip_ratio_exceeded"),
        (lambda: limits.check_depth(25), "zip_depth_exceeded"),
    ]
    for call, code in cases:
        with pytest.raises(ZipRejected) as caught:
            call()
        assert caught.value.code == code


# ---- inspection ---------------------------------------------------------------------------------


def test_inspection_summary_and_root_stripping() -> None:
    data = _build(
        [
            ("repo/", b""),
            ("repo/src/", b""),
            ("repo/src/app.py", b"print(1)\n"),
            ("repo/README.md", b"hi"),
        ]
    )
    result = _inspect(data)
    assert result.root_stripped is True
    assert [e.path for e in result.entries] == ["src", "src/app.py", "README.md"]
    assert [e.path for e in result.files_to_unpack()] == ["src/app.py", "README.md"]
    assert result.entry_count == 4
    assert result.declared_uncompressed_bytes == 11
    assert result.compressed_bytes == len(data)
    assert result.aggregate_ratio == f"{11 / len(data):.2f}"
    assert result.excluded_counts == {"env_file": 0, "directory": 0}


@pytest.mark.parametrize(
    "entries",
    [
        [("a/x.txt", b"1"), ("b/y.txt", b"2")],
        [("a/x.txt", b"1"), ("top.txt", b"2")],
        [("only.txt", b"1")],
    ],
)
def test_root_is_not_stripped_without_a_single_top_directory(
    entries: list[tuple[str, bytes]],
) -> None:
    result = _inspect(_build(entries))
    assert result.root_stripped is False
    assert [e.path for e in result.entries] == [name for name, _ in entries]


def test_empty_archive_inspects_to_nothing() -> None:
    result = _inspect(_build([]))
    assert result.entries == ()
    assert (result.entry_count, result.root_stripped) == (0, False)


def test_excluded_entries_are_counted_and_never_read() -> None:
    marker = b"SECRET-MARKER-" * 8
    data = _build(
        [
            ("repo/src/app.py", b"ok"),
            ("repo/.env", marker),
            ("repo/.env.production", marker),
            ("repo/config/.env.local", marker),
            ("repo/node_modules/x/package.json", marker),
            ("repo/.git/config", marker),
        ]
    )
    reads: list[bytes] = []

    class Counting(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            chunk = super().read(size)
            reads.append(chunk)
            return chunk

    result = inspect_archive(Counting(data), _limits())
    assert marker[:14] not in b"".join(reads)
    assert result.root_stripped is True
    assert result.excluded_counts == {"env_file": 3, "directory": 2}
    assert [e.path for e in result.files_to_unpack()] == ["src/app.py"]
    assert result.entry_count == 6
    assert result.declared_uncompressed_bytes == 2 + 5 * len(marker)


def test_excluded_names_do_not_affect_root_detection() -> None:
    result = _inspect(_build([("repo/a.txt", b"1"), (".env", b"X=1")]))
    assert result.root_stripped is True
    env = next(e for e in result.entries if e.excluded == "env_file")
    assert env.path == ".env"


def _hostile(real: str, content: bytes = b"x") -> bytes:
    """Archive whose only entry is named ``real`` (written via a same-size placeholder)."""
    placeholder = "p" * len(real.encode("utf-8"))
    return _rename(_build([(placeholder, content)]), placeholder, real)


@pytest.mark.parametrize(
    "real",
    [
        "../evil.txt",
        "a/../../evil.txt",
        "/abs.txt",
        "C:\\abs.txt",
        "\\\\server\\share\\x",
        "a\\..\\..\\x",
        "name\x00x",
        "trail..",
        "CON.txt",
        "file.txt:stream",
    ],
)
def test_hostile_names_reject_the_archive(real: str) -> None:
    assert _code(_hostile(real)) == "zip_entry_unsafe_path"


def test_long_names_and_depth() -> None:
    assert _code(_build([("a" * 300, b"x")])) == "zip_name_too_long"
    assert _code(_build([("/".join(["d"] * 6) + "/f", b"x")]), _limits(max_depth=4)) == (
        "zip_depth_exceeded"
    )
    assert _inspect(_build([("d/d/d/f", b"x")]), _limits(max_depth=4)).entry_count == 1


@pytest.mark.filterwarnings("ignore:Duplicate name:UserWarning")
def test_duplicate_and_case_collision_and_file_directory_clash() -> None:
    assert _code(_build([("a.txt", b"1"), ("a.txt", b"2")])) == "zip_duplicate_entry"
    assert _code(_build([("A.txt", b"1"), ("a.TXT", b"2")])) == "zip_duplicate_entry"
    assert _code(_build([("e\u0301.txt", b"1"), ("\u00e9.txt", b"2")])) == "zip_duplicate_entry"
    assert _code(_build([("a", b"1"), ("a/b", b"2")])) == "zip_duplicate_entry"
    assert _code(_build([("a/b", b"2"), ("a", b"1")])) == "zip_duplicate_entry"


def test_symlink_special_files_and_permission_bits() -> None:
    def attrs(mode: int) -> dict[str, int]:
        return {"x": mode << 16}

    assert _code(_build([("x", b"t")], attrs=attrs(stat.S_IFLNK | 0o777))) == "zip_entry_symlink"
    assert _code(_build([("x", b"")], attrs=attrs(stat.S_IFCHR | 0o600))) == (
        "zip_entry_special_file"
    )
    assert _code(_build([("x", b"")], attrs=attrs(stat.S_IFIFO | 0o600))) == (
        "zip_entry_special_file"
    )
    assert _code(_build([("x", b"t")], attrs={"x": 0x400})) == "zip_entry_symlink"
    setuid = _inspect(_build([("x", b"t")], attrs=attrs(stat.S_IFREG | 0o4755)))
    assert [e.path for e in setuid.entries] == ["x"]


def test_encryption_and_compression_method() -> None:
    plain = _build([("a.txt", b"hello")])
    assert _code(_patch(plain, 0, 8, struct.pack("<H", 0x1))) == "zip_encrypted"
    assert _code(_patch(plain, 0, 10, struct.pack("<H", 12))) == "zip_unsupported_compression"
    assert _code(_patch(plain, 0, 10, struct.pack("<H", 99))) == "zip_unsupported_compression"
    deflated = _build([("a.txt", b"hello" * 50)], method=zipfile.ZIP_DEFLATED)
    assert _inspect(deflated).entry_count == 1


def test_archive_level_limits() -> None:
    data = _build([(f"f{i}.txt", b"x" * 50) for i in range(4)])
    assert _code(data, _limits(max_bytes=len(data) - 1)) == "zip_too_large"
    assert _code(data, _limits(max_entries=3)) == "zip_entry_count_exceeded"
    assert _code(data, _limits(max_uncompressed_bytes=199)) == "zip_uncompressed_size_exceeded"
    bomb = _build([("z.bin", b"\0" * 2_000_000)], method=zipfile.ZIP_DEFLATED)
    assert len(bomb) < 5000
    assert _code(bomb) == "zip_ratio_exceeded"
    assert _inspect(bomb, _limits(max_ratio=1000)).entry_count == 1


def test_overlapping_local_headers() -> None:
    data = _build([("a.txt", b"x" * 40), ("b.txt", b"y" * 40)])
    first_offset = struct.unpack_from("<L", data, _central_offsets(data)[0] + 42)[0]
    overlapped = _patch(data, 1, 42, struct.pack("<L", first_offset))
    assert _code(overlapped) == "zip_overlapping_entries"
    # an entry whose compressed size runs into the next one
    assert _code(_patch(data, 0, 20, struct.pack("<L", 200))) == "zip_overlapping_entries"
    # an entry whose range reaches the central directory
    assert _code(_patch(data, 1, 20, struct.pack("<L", 60))) == "zip_overlapping_entries"
    assert _inspect(data).entry_count == 2


def test_container_structure_errors() -> None:
    data = _build([("a.txt", b"x")])
    assert _code(b"not a zip at all") == "zip_not_a_zip"
    assert _code(b"") == "zip_not_a_zip"
    assert _code(_patch_eocd(data, 4, struct.pack("<H", 1))) == "zip_multi_disk"
    broken = data.replace(b"PK\x01\x02", b"PK\x01\x09", 1)
    assert _code(broken) == "zip_truncated"
    assert _code(_patch_eocd(data, 10, struct.pack("<H", 5))) == "zip_multi_disk"


def _patch_eocd(data: bytes, field_offset: int, packed: bytes) -> bytes:
    at = data.rfind(b"PK\x05\x06") + field_offset
    return data[:at] + packed + data[at + len(packed) :]


def test_rejection_never_echoes_names_or_content() -> None:
    data = _hostile("../../secret-x.txt", b"TOPSECRET")
    with pytest.raises(ZipRejected) as caught:
        _inspect(data)
    text = f"{caught.value!s} {caught.value!r} {caught.value.args}"
    assert "secret" not in text and "TOPSECRET" not in text
    assert text.count("zip_entry_unsafe_path") >= 1
