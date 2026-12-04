"""Malicious-archive tests for the ZIP unpacker (cloud-security task 38.3, R33 criterion 14).

Every archive is generated while the test runs (``tests/helpers/zip_builder.py``). For each one
the test asserts the exact reason code or the success result, and also that:

* the snapshot of the parent tree is identical before and after (nothing written outside the
  work directory, nothing left inside it);
* the run directory is gone afterwards;
* a counting wrapper on the archive file, ``builtins.open`` and ``os.open`` shows zero reads of
  the compressed data of excluded entries and no file created for them;
* the Python memory peak (tracemalloc) stays under an in-process budget.

The memory bound of the *sandbox variant* (R35 criterion 4) is skipped: that variant does not
exist until tasks 40.2 onward.
"""

from __future__ import annotations

import io
import os
import subprocess
import tracemalloc
import zipfile
from pathlib import Path
from typing import Any, BinaryIO, cast

import pytest
from zogo_cloud.zip.inspect import inspect_archive
from zogo_cloud.zip.limits import ArchiveLimits, ZipRejected
from zogo_cloud.zip.unpack import UnpackResult, unpack_archive, unpack_into, unpacked
from zogo_cloud.zip.workdir import (
    WorkDirInvalid,
    create_run_dir,
    is_link_or_reparse,
    remove_tree_no_follow,
    validate_work_dir,
)

from tests.helpers.zip_builder import (
    CRITERION_14_ITEMS,
    ENV_MARKER,
    MALICIOUS_CASES,
    BuiltZip,
    CountingReader,
    FsRecorder,
    MaliciousCase,
    build_raw_zip,
    snapshot_tree,
    stored_entry,
)

# The Python-level peak while unpacking the largest case here (a 10 MiB inflation that stops at
# its first 64 KiB chunk) is far below this. The real bound, ZOGO_CLOUD_ANALYSIS_MAX_MEMORY_MB,
# applies to the sandbox child, which does not exist yet.
IN_PROCESS_PEAK_BUDGET = 32 * 1024 * 1024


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


def _bytes_of(case: MaliciousCase) -> tuple[bytes, BuiltZip | None]:
    built = case.build()
    if isinstance(built, bytes):
        return built, None
    return built.data, built


def _under(path: str, root: Path) -> bool:
    return os.path.normcase(path).startswith(os.path.normcase(str(root)) + os.sep)


@pytest.fixture
def arena(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """(tree root, work dir, archive path). The work dir is deep so that ``../..`` stays inside."""
    work = validate_work_dir(str(tmp_path / "area" / "inner" / "zip-work"))
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "canary.txt").write_text("canary")
    (tmp_path / "incoming").mkdir()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)  # a relative write would land inside the snapshot
    return tmp_path, work, tmp_path / "incoming" / "upload.zip"


def test_every_criterion_14_item_has_a_generated_archive() -> None:
    covered = {item for case in MALICIOUS_CASES for item in case.items}
    assert set(CRITERION_14_ITEMS) <= covered
    assert len({case.case_id for case in MALICIOUS_CASES}) == len(MALICIOUS_CASES)


@pytest.mark.parametrize("case", MALICIOUS_CASES, ids=lambda case: case.case_id)
def test_malicious_archive(
    case: MaliciousCase,
    arena: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, work, archive_path = arena
    data, built = _bytes_of(case)
    archive_path.write_bytes(data)
    limits = _limits(**case.limits)
    before = snapshot_tree(root)
    recorder = FsRecorder()
    parsed: list[object] = []
    result: UnpackResult | None = None
    rejection: ZipRejected | None = None

    with monkeypatch.context() as patch:
        recorder.install(patch)
        real_init = zipfile.ZipFile.__init__

        def spy_init(self: zipfile.ZipFile, file: Any, *args: Any, **kwargs: Any) -> None:
            parsed.append(file)
            real_init(self, file, *args, **kwargs)

        patch.setattr(zipfile.ZipFile, "__init__", spy_init)
        tracemalloc.start()
        try:
            with open(archive_path, "rb", buffering=0) as raw:
                reader = CountingReader(raw)
                source = cast("BinaryIO", reader)
                if case.expected_code is None:
                    with unpacked(source, limits, work) as result:
                        _assert_success(case, built, result, recorder)
                        run_root = result.root
                    assert not run_root.exists()
                else:
                    with pytest.raises(ZipRejected) as caught:
                        unpack_archive(source, limits, work)
                    rejection = caught.value
        finally:
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

    # exact reason code, and nothing but the code in the message
    if case.expected_code is not None:
        assert rejection is not None
        assert rejection.code == case.expected_code
        assert str(rejection) == case.expected_code

    # the archive was inspected before the central directory was parsed, when the case says so
    if case.forbid_zipfile_parse:
        assert parsed == []

    # no file outside the work directory, and the work directory is clean again
    assert snapshot_tree(root) == before
    assert list(work.iterdir()) == []
    assert (root / "outside" / "canary.txt").read_text() == "canary"
    for created in recorder.created:
        assert _under(created, work)

    # excluded entries: zero reads of their compressed data, no file created for them
    if built is not None:
        for start, end in built.excluded_ranges:
            assert not reader.touched(start, end)
        for label in case.must_read:
            assert reader.touched(*built.range_of(label)), label
    assert not any(ENV_MARKER in chunk for chunk in _read_chunks(data, reader))
    for created in recorder.created:
        names = os.path.normcase(created).split(os.sep)
        assert ".env" not in names
        assert "node_modules" not in names
        assert ".git" not in names

    # bytes actually written are bounded where the case says so
    if case.max_bytes_written is not None:
        assert recorder.bytes_written <= case.max_bytes_written

    # memory
    assert peak < IN_PROCESS_PEAK_BUDGET


def _read_chunks(data: bytes, reader: CountingReader) -> list[bytes]:
    return [data[start:end] for start, end in reader.reads]


def _assert_success(
    case: MaliciousCase,
    built: BuiltZip | None,
    result: UnpackResult,
    recorder: FsRecorder,
) -> None:
    assert tuple(sorted(result.files)) == case.expected_files
    on_disk = sorted(
        path.relative_to(result.root).as_posix()
        for path in result.root.rglob("*")
        if path.is_file() and not is_link_or_reparse(path)
    )
    assert on_disk == list(case.expected_files)
    assert result.summary["limits_hit"] == []
    assert result.summary["root_stripped"] is case.root_stripped
    assert result.summary["extracted_file_count"] == len(case.expected_files)
    created = sorted(
        Path(path).relative_to(result.root).as_posix()
        for path in recorder.created
        if _under(path, result.root)
    )
    assert created == list(case.expected_files)
    summary_text = repr(result.summary)
    assert "zogo-comment" not in summary_text  # the archive comment is stored nowhere
    if built is not None and case.case_id == "excluded_entries_never_read":
        assert result.summary["excluded_counts"] == {"env_file": 3, "directory": 2}
        assert result.summary["entry_count"] == 7
        for relative in (".env", ".env.production", "config", "node_modules", ".git"):
            assert not (result.root / relative).exists()
    if case.case_id == "nested_zip_is_stored_never_opened":
        # the inner archive is an ordinary file: its bytes are written as they are, and it is
        # never parsed (the two ZipFile constructions are inspection and unpack of the outer one)
        inner = (result.root / "inner.zip").read_bytes()
        assert inner.startswith(b"PK\x03\x04")
        assert zipfile.is_zipfile(result.root / "inner.zip")  # intact, merely not opened by us


def test_nested_zip_is_never_parsed_by_the_unpacker(
    arena: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, work, _archive = arena
    case = next(item for item in MALICIOUS_CASES if item.case_id.startswith("nested_zip"))
    built = case.build()
    assert isinstance(built, BuiltZip)
    seen: list[int] = []
    real_init = zipfile.ZipFile.__init__

    def spy_init(self: zipfile.ZipFile, file: Any, *args: Any, **kwargs: Any) -> None:
        stream = cast("BinaryIO", file)
        stream.seek(0)
        seen.append(len(stream.read()))
        stream.seek(0)
        real_init(self, file, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "__init__", spy_init)
    with unpacked(io.BytesIO(built.data), _limits(), work) as result:
        assert result.files == ("inner.zip",)
    assert seen == [len(built.data)] * 2  # inspection and unpack of the outer archive only


# --- extra regression cases around the criterion list -------------------------------------------


def test_excluded_entries_leave_no_trace_in_the_inspection_plan() -> None:
    built = build_raw_zip(
        [
            stored_entry("p/ok.txt", b"ok"),
            stored_entry("p/.env", ENV_MARKER, excluded=True),
            stored_entry("p/.git/config", ENV_MARKER, excluded=True),
        ]
    )
    inspection = inspect_archive(io.BytesIO(built.data), _limits())
    assert [item.path for item in inspection.files_to_unpack()] == ["ok.txt"]
    assert inspection.excluded_counts == {"env_file": 1, "directory": 1}


def test_archive_comment_is_not_kept(arena: tuple[Path, Path, Path]) -> None:
    case = next(item for item in MALICIOUS_CASES if item.case_id == "comment_of_65535_bytes")
    built = case.build()
    assert isinstance(built, BuiltZip)
    assert len(built.data) - built.eocd_offset == 22 + 65535
    with unpacked(io.BytesIO(built.data), _limits(), arena[1]) as result:
        assert "comment" not in repr(result.summary)
        assert b"zogo-comment" not in (result.root / "a.txt").read_bytes()


def _make_dir_link(link: Path, target: Path) -> None:
    """A directory symlink, or a junction on Windows. Skips only when neither can be created."""
    if os.name == "nt":
        outcome = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=False,
        )
        if outcome.returncode != 0:
            pytest.skip("directory junction could not be created on this host")
        return
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks could not be created (missing privilege)")


def test_work_dir_that_is_a_link_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "link"
    _make_dir_link(link, target)
    try:
        with pytest.raises(WorkDirInvalid) as caught:
            validate_work_dir(str(link))
        assert "ZOGO_CLOUD_ZIP_WORK_DIR" in str(caught.value)
        assert list(target.iterdir()) == []
    finally:
        if os.name == "nt":
            os.rmdir(link)
        else:
            link.unlink()


def test_planted_link_at_a_parent_segment_is_not_written_through(tmp_path: Path) -> None:
    """A link at ``dir/`` in the run directory must stop the write (symlink where permitted)."""
    outside = tmp_path / "outside"
    outside.mkdir()
    work = validate_work_dir(str(tmp_path / "zip-work"))
    built = build_raw_zip([stored_entry("dir/a.txt", b"new"), stored_entry("z.txt", b"z")])
    inspection = inspect_archive(io.BytesIO(built.data), _limits())
    run = create_run_dir(work)
    _make_dir_link(run / "dir", outside)
    try:
        with pytest.raises(ZipRejected) as caught:
            unpack_into(io.BytesIO(built.data), inspection, _limits(), run)
        assert caught.value.code == "zip_entry_unsafe_path"
        assert list(outside.iterdir()) == []
    finally:
        remove_tree_no_follow(run)
    assert list(outside.iterdir()) == []


@pytest.mark.skip(
    reason=(
        "the sandbox variant (R35 criterion 4, ZOGO_CLOUD_ANALYSIS_MAX_MEMORY_MB) is built in "
        "tasks 40.2 onward and does not exist yet; the in-process tracemalloc bound is asserted "
        "for every archive in test_malicious_archive instead"
    )
)
def test_peak_memory_below_sandbox_setting_in_the_sandbox_variant() -> None:
    raise AssertionError("wire the malicious-archive matrix to the sandbox launcher")
