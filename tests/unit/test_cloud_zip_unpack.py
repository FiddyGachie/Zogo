"""Unit tests for zip/workdir.py, zip/unpack.py and zip/retention.py (task 38.2).

Archives are generated in the test. The exhaustive malicious suite is task 38.3.
"""

from __future__ import annotations

import io
import os
import stat
import struct
import subprocess
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from platform_core.permissions import Role
from platform_core.repositories.errors import NotFound
from platform_core.request_context import RequestContext
from platform_core.storage.adapter import StorageUnavailable
from platform_core.storage.memory import InMemoryStorageAdapter
from zogo_cloud.store import CloudStore
from zogo_cloud.zip.inspect import inspect_archive
from zogo_cloud.zip.limits import ArchiveLimits, ZipRejected
from zogo_cloud.zip.retention import (
    StoredZipUpload,
    SweepScheduler,
    sweep_expired_uploads,
    sweep_stale_run_dirs,
)
from zogo_cloud.zip.unpack import unpack_archive, unpack_into, unpacked
from zogo_cloud.zip.workdir import (
    WorkDirInvalid,
    create_run_dir,
    is_link_or_reparse,
    remove_tree_no_follow,
    validate_work_dir,
)

requires_windows = pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")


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


def _build(entries: Sequence[tuple[str, bytes]], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.compress_type = method
            archive.writestr(info, data)
    return buffer.getvalue()


def _lie_about_size(data: bytes, declared: int) -> bytes:
    """Rewrite the declared uncompressed size of the first central-directory record."""
    at = data.index(b"PK\x01\x02")
    return data[: at + 24] + struct.pack("<L", declared) + data[at + 28 :]


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return validate_work_dir(str(tmp_path / "zip-work"))


def _tree(root: Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and not p.is_symlink()
    )


def _residue(work: Path) -> list[str]:
    return sorted(p.name for p in work.iterdir())


SAMPLE = [
    ("proj/", b""),
    ("proj/app.py", b"print('hi')\n" * 50),
    ("proj/pkg/mod.py", b"x = 1\n"),
    ("proj/.env", b"SECRET=1\n"),
    ("proj/node_modules/a/index.js", b"module.exports = 1\n"),
    ("proj/readme.txt", b"hello\n"),
]


# --- work directory --------------------------------------------------------------------------


def test_work_dir_is_created_and_returned_resolved(tmp_path: Path) -> None:
    target = validate_work_dir(str(tmp_path / "w" / "zip"))
    assert target.is_dir()
    assert target == (tmp_path / "w" / "zip").resolve()


def test_relative_work_dir_is_refused_naming_only_the_setting() -> None:
    with pytest.raises(WorkDirInvalid) as caught:
        validate_work_dir("relative/dir")
    assert "ZOGO_CLOUD_ZIP_WORK_DIR" in str(caught.value)
    assert "relative" not in str(caught.value)


def test_work_dir_inside_checkout_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    with pytest.raises(WorkDirInvalid):
        validate_work_dir(str(root / "work"), str(root))


def test_work_dir_inside_git_tree_is_refused(tmp_path: Path) -> None:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(WorkDirInvalid):
        validate_work_dir(str(tmp_path / "repo" / "work"))


def test_work_dir_that_is_a_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "f").write_text("x")
    with pytest.raises(WorkDirInvalid):
        validate_work_dir(str(tmp_path / "f"))


def test_run_dir_is_private_and_unique(work: Path) -> None:
    first, second = create_run_dir(work), create_run_dir(work)
    assert first != second
    assert first.parent == work
    if os.name == "posix":
        assert stat.S_IMODE(first.stat().st_mode) == 0o700


# --- unpack ----------------------------------------------------------------------------------


def test_successful_unpack_equals_inspected_listing(work: Path) -> None:
    data = _build(SAMPLE)
    inspection = inspect_archive(io.BytesIO(data), _limits())
    expected = sorted(item.path for item in inspection.files_to_unpack())
    result = unpack_archive(io.BytesIO(data), _limits(), work)
    try:
        assert _tree(result.root) == expected == sorted(result.files)
        assert expected == ["app.py", "pkg/mod.py", "readme.txt"]
        assert result.summary["extracted_file_count"] == 3
        assert result.summary["limits_hit"] == []
        assert result.summary["root_stripped"] is True
        assert result.summary["excluded_counts"] == {"env_file": 1, "directory": 1}
        assert (result.root / "app.py").read_bytes() == b"print('hi')\n" * 50
    finally:
        remove_tree_no_follow(result.root)


def test_excluded_entries_are_never_opened_or_written(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    original = zipfile.ZipFile.open

    def spy(self: zipfile.ZipFile, name: object, *args: object, **kwargs: object) -> object:
        info = name if isinstance(name, zipfile.ZipInfo) else self.getinfo(str(name))
        opened.append(info.filename)
        return original(self, name, *args, **kwargs)  # type: ignore[arg-type]

    data = _build(SAMPLE)
    monkeypatch.setattr(zipfile.ZipFile, "open", spy)
    result = unpack_archive(io.BytesIO(data), _limits(), work)
    try:
        assert sorted(opened) == ["proj/app.py", "proj/pkg/mod.py", "proj/readme.txt"]
        assert not (result.root / ".env").exists()
        assert not (result.root / "node_modules").exists()
    finally:
        remove_tree_no_follow(result.root)


def test_file_over_single_file_limit_is_skipped_not_failed(work: Path) -> None:
    data = _build([("big.txt", b"a" * 5000), ("small.txt", b"b")])
    result = unpack_archive(io.BytesIO(data), _limits(max_file_bytes=1000), work)
    try:
        assert result.files == ("small.txt",)
        assert result.skipped_too_large == ("big.txt",)
    finally:
        remove_tree_no_follow(result.root)


def test_result_tree_is_read_only(work: Path) -> None:
    result = unpack_archive(io.BytesIO(_build(SAMPLE)), _limits(), work)
    try:
        target = result.root / "app.py"
        with pytest.raises(PermissionError):
            target.open("ab")
        assert not os.access(target, os.W_OK)
        if os.name == "posix":
            with pytest.raises(PermissionError):
                (result.root / "new.txt").write_text("x")
            assert stat.S_IMODE(target.stat().st_mode) == 0o400
            assert stat.S_IMODE((result.root / "pkg").stat().st_mode) == 0o500
    finally:
        remove_tree_no_follow(result.root)
    assert not result.root.exists()


def test_lying_declared_size_aborts_on_actual_bytes(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"A" * 200_000
    data = _lie_about_size(_build([("a.txt", payload)]), 10)
    written: list[int] = []
    real_write = os.write

    def counting(fd: int, view: object) -> int:
        count = real_write(fd, view)  # type: ignore[arg-type]
        written.append(count)
        return count

    monkeypatch.setattr(os, "write", counting)
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), _limits(max_ratio=1000), work)
    assert caught.value.code == "zip_size_mismatch"
    assert sum(written) <= 10
    assert _residue(work) == []


def test_actual_bytes_over_repo_limit_abort_early(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _build([(f"f{i}.txt", b"z" * 400_000) for i in range(6)])
    written: list[int] = []
    real_write = os.write

    def counting(fd: int, view: object) -> int:
        count = real_write(fd, view)  # type: ignore[arg-type]
        written.append(count)
        return count

    monkeypatch.setattr(os, "write", counting)
    limits = _limits(max_repo_bytes=1_000_000, max_file_bytes=500_000, max_ratio=1000)
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), limits, work)
    assert caught.value.code == "zip_extracted_size_exceeded"
    assert sum(written) <= 1_000_000
    assert _residue(work) == []


def test_per_entry_ratio_is_checked_on_actual_output(work: Path) -> None:
    data = _build([("zeros.bin", b"\0" * 3_000_000), ("noise.bin", os.urandom(200_000))])
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), _limits(max_ratio=100, max_file_bytes=5_000_000), work)
    assert caught.value.code == "zip_ratio_exceeded"
    assert _residue(work) == []


def test_declared_larger_than_actual_is_a_size_mismatch(work: Path) -> None:
    data = _lie_about_size(_build([("a.txt", b"short")]), 500)
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), _limits(max_ratio=1000), work)
    assert caught.value.code == "zip_size_mismatch"
    assert _residue(work) == []


def test_unpack_timeout_uses_the_injected_clock(work: Path) -> None:
    ticks = iter([0.0, 0.0, 1000.0, 1000.0, 1000.0, 1000.0])
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(
            io.BytesIO(_build([("a.txt", b"a")])),
            _limits(unpack_timeout_seconds=60),
            work,
            clock=lambda: next(ticks, 1000.0),
        )
    assert caught.value.code == "zip_unpack_timeout"
    assert _residue(work) == []


def test_file_count_over_limit_fails(work: Path) -> None:
    data = _build([(f"f{i}.txt", b"x") for i in range(5)])
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), _limits(max_files=3), work)
    assert caught.value.code == "zip_entry_count_exceeded"
    assert _residue(work) == []


def test_preexisting_file_at_target_is_refused(work: Path) -> None:
    data = _build([("a.txt", b"new")])
    inspection = inspect_archive(io.BytesIO(data), _limits())
    run = create_run_dir(work)
    (run / "a.txt").write_bytes(b"old")
    with pytest.raises(ZipRejected) as caught:
        unpack_into(io.BytesIO(data), inspection, _limits(), run)
    assert caught.value.code == "zip_duplicate_entry"
    assert (run / "a.txt").read_bytes() == b"old"


def test_preexisting_file_link_at_target_is_refused_and_not_written_through(
    work: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"keep")
    data = _build([("a.txt", b"new")])
    inspection = inspect_archive(io.BytesIO(data), _limits())
    run = create_run_dir(work)
    try:
        os.symlink(outside, run / "a.txt")
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks need privileges on this platform")
    with pytest.raises(ZipRejected):
        unpack_into(io.BytesIO(data), inspection, _limits(), run)
    assert outside.read_bytes() == b"keep"


def test_preexisting_file_where_a_directory_is_needed_is_refused(work: Path) -> None:
    data = _build([("d/a.txt", b"new"), ("z.txt", b"z")])
    inspection = inspect_archive(io.BytesIO(data), _limits())
    run = create_run_dir(work)
    (run / "d").write_bytes(b"i am a file")
    with pytest.raises(ZipRejected) as caught:
        unpack_into(io.BytesIO(data), inspection, _limits(), run)
    assert caught.value.code == "zip_entry_unsafe_path"


@requires_windows
def test_junction_at_parent_segment_is_refused_and_target_untouched(
    work: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    data = _build([("d/a.txt", b"new"), ("z.txt", b"z")])
    inspection = inspect_archive(io.BytesIO(data), _limits())
    run = create_run_dir(work)
    junction = run / "d"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        check=True,
        capture_output=True,
    )
    try:
        with pytest.raises(ZipRejected) as caught:
            unpack_into(io.BytesIO(data), inspection, _limits(), run)
        assert caught.value.code == "zip_entry_unsafe_path"
        assert list(outside.iterdir()) == []
    finally:
        os.rmdir(junction)


def test_cleanup_on_success_leaves_no_residue(work: Path) -> None:
    with unpacked(io.BytesIO(_build(SAMPLE)), _limits(), work) as result:
        assert result.root.is_dir()
        root = result.root
    assert not root.exists()
    assert _residue(work) == []


def test_cleanup_on_body_failure_leaves_no_residue(work: Path) -> None:
    with pytest.raises(RuntimeError), unpacked(io.BytesIO(_build(SAMPLE)), _limits(), work):
        raise RuntimeError("boom")
    assert _residue(work) == []


def test_cleanup_failure_is_reported_not_raised(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reported: list[bool] = []

    def failing(_path: object) -> None:
        raise PermissionError

    monkeypatch.setattr("zogo_cloud.zip.workdir.remove_tree_no_follow", failing)
    with unpacked(
        io.BytesIO(_build(SAMPLE)),
        _limits(),
        work,
        on_cleanup_failed=lambda: reported.append(True),
    ):
        pass
    assert reported == [True]
    monkeypatch.undo()
    for leftover in work.iterdir():
        remove_tree_no_follow(leftover)


def test_rejection_does_not_echo_names_or_paths(work: Path, tmp_path: Path) -> None:
    data = _lie_about_size(_build([("secret-name.txt", b"abcdef")]), 1)
    with pytest.raises(ZipRejected) as caught:
        unpack_archive(io.BytesIO(data), _limits(), work)
    text = f"{caught.value!s}{caught.value!r}"
    assert "secret-name" not in text
    assert str(tmp_path) not in text


# --- non-following delete and run-directory sweep ---------------------------------------------


def test_remove_tree_deletes_read_only_tree(work: Path) -> None:
    result = unpack_archive(io.BytesIO(_build(SAMPLE)), _limits(), work)
    remove_tree_no_follow(result.root)
    assert not result.root.exists()


@requires_windows
def test_delete_does_not_follow_a_junction_inside_the_tree(work: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    run = create_run_dir(work)
    (run / "sub").mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(run / "sub" / "j"), str(outside)],
        check=True,
        capture_output=True,
    )
    assert is_link_or_reparse(run / "sub" / "j")
    remove_tree_no_follow(run)
    assert not run.exists()
    assert (outside / "keep.txt").read_text() == "keep"


@pytest.mark.skipif(os.name == "nt", reason="directory symlinks need privileges on Windows")
def test_delete_does_not_follow_a_symlink_inside_the_tree(work: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    run = create_run_dir(work)
    os.symlink(outside, run / "j", target_is_directory=True)
    remove_tree_no_follow(run)
    assert not run.exists()
    assert (outside / "keep.txt").read_text() == "keep"


def _age(path: Path, minutes: int) -> None:
    stamp = path.stat().st_mtime - minutes * 60
    os.utime(path, (stamp, stamp))


def test_sweep_removes_stale_and_keeps_fresh_and_foreign(work: Path) -> None:
    stale, fresh = create_run_dir(work), create_run_dir(work)
    (stale / "f.txt").write_text("x")
    foreign = work / "not-a-run"
    foreign.mkdir()
    _age(stale, 500)
    _age(foreign, 500)
    outcome = sweep_stale_run_dirs(work, max_age_minutes=120)
    assert (outcome.removed, outcome.failed, outcome.kept_fresh) == (1, 0, 1)
    assert not stale.exists()
    assert fresh.exists()
    assert foreign.exists()


def test_sweep_keeps_stale_directory_of_an_active_mission(work: Path) -> None:
    run = create_run_dir(work)
    _age(run, 500)
    outcome = sweep_stale_run_dirs(work, max_age_minutes=120, is_active=lambda name: True)
    assert outcome.removed == 0
    assert run.exists()


@requires_windows
def test_sweep_never_follows_a_junction_in_the_work_dir(work: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    link = work / ("run-" + "a" * 32)
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
    )
    # The junction is new; push the clock forward so that it counts as stale.
    outcome = sweep_stale_run_dirs(
        work, max_age_minutes=10, now_epoch=lambda: link.lstat().st_mtime + 3600
    )
    assert outcome.removed == 1
    assert not os.path.lexists(link)
    assert (outside / "keep.txt").read_text() == "keep"


@pytest.mark.skipif(os.name == "nt", reason="directory symlinks need privileges on Windows")
def test_sweep_never_follows_a_symlink_in_the_work_dir(work: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    link = work / ("run-" + "b" * 32)
    os.symlink(outside, link, target_is_directory=True)
    outcome = sweep_stale_run_dirs(
        work, max_age_minutes=10, now_epoch=lambda: link.lstat().st_mtime + 3600
    )
    assert outcome.removed == 1
    assert (outside / "keep.txt").read_text() == "keep"


def test_scheduler_runs_each_job_at_its_interval(work: Path) -> None:
    calls: list[str] = []
    scheduler = SweepScheduler(
        lambda: calls.append("dir"),
        lambda: calls.append("expiry"),
        directory_interval=600,
        expiry_interval=3600,
    )
    assert scheduler.tick(0) == 2  # startup
    assert scheduler.tick(300) == 0
    assert scheduler.tick(600) == 1
    assert scheduler.tick(3600) == 2
    assert calls == ["dir", "expiry", "dir", "dir", "expiry"]


def test_scheduler_survives_a_failing_job() -> None:
    calls: list[str] = []

    def bad() -> None:
        raise RuntimeError

    scheduler = SweepScheduler(bad, lambda: calls.append("expiry"))
    assert scheduler.tick(0) == 2
    assert calls == ["expiry"]


# --- object expiry sweep ----------------------------------------------------------------------

TENANT_A = UUID("00000000-0000-0000-0000-00000000000a")
TENANT_B = UUID("00000000-0000-0000-0000-00000000000b")
NOW = datetime(2025, 1, 10, tzinfo=UTC)


def _ctx(tenant_id: UUID) -> RequestContext:
    return RequestContext(
        subject="worker",
        issuer="https://issuer.test",
        tenant_id=tenant_id,
        tenant_name="t",
        app_id="cloud",
        role=Role.OWNER,
        correlation_id="corr-retention-0001",
    )


def _upload(tenant: UUID, key: str, *, days: int, state: str = "stored") -> StoredZipUpload:
    return StoredZipUpload(
        tenant_id=tenant,
        upload_id=uuid4(),
        object_key=key,
        object_state=state,
        retention_until=NOW + timedelta(days=days),
    )


def test_expiry_sweep_deletes_only_expired_objects_and_audits() -> None:
    storage = InMemoryStorageAdapter()
    store = CloudStore()
    for tenant, key in ((TENANT_A, "zip/old"), (TENANT_A, "zip/new"), (TENANT_B, "zip/old")):
        storage.put(_ctx(tenant), key, b"PK", "application/zip")
    old = _upload(TENANT_A, "zip/old", days=-1)
    new = _upload(TENANT_A, "zip/new", days=3)
    other = _upload(TENANT_B, "zip/old", days=-2)
    done = _upload(TENANT_A, "zip/gone", days=-5, state="deleted")
    marked: list[UUID] = []
    outcome = sweep_expired_uploads(
        [old, new, other, done],
        now=NOW,
        storage=storage,
        ctx_for_tenant=_ctx,
        store=store,
        mark_expired=lambda row: marked.append(row.upload_id),
        correlation_id="corr-retention-0001",
    )
    assert (outcome.expired, outcome.failed) == (2, 0)
    assert marked == [old.upload_id, other.upload_id]
    with pytest.raises(NotFound):
        storage.get(_ctx(TENANT_A), "zip/old")
    assert storage.get(_ctx(TENANT_A), "zip/new") == b"PK"
    events_a = store.audit_events(TENANT_A)
    events_b = store.audit_events(TENANT_B)
    assert [e["action"] for e in events_a] == ["cloud_zip_expired"]
    assert events_a[0]["upload_id"] == str(old.upload_id)
    assert events_a[0]["correlation_id"] == "corr-retention-0001"
    assert [e["upload_id"] for e in events_b] == [str(other.upload_id)]
    assert "zip/old" not in repr(events_a)


def test_expiry_of_an_already_missing_object_still_expires() -> None:
    store = CloudStore()
    row = _upload(TENANT_A, "zip/missing", days=-1)
    outcome = sweep_expired_uploads(
        [row],
        now=NOW,
        storage=InMemoryStorageAdapter(),
        ctx_for_tenant=_ctx,
        store=store,
        mark_expired=lambda _row: None,
        correlation_id="corr-retention-0001",
    )
    assert outcome.expired == 1
    assert len(store.audit_events(TENANT_A)) == 1


def test_expiry_with_unavailable_storage_keeps_the_row_stored() -> None:
    class Down(InMemoryStorageAdapter):
        def delete(self, ctx: RequestContext, relative_key: str) -> None:
            raise StorageUnavailable

    store = CloudStore()
    marked: list[object] = []
    outcome = sweep_expired_uploads(
        [_upload(TENANT_A, "zip/old", days=-1)],
        now=NOW,
        storage=Down(),
        ctx_for_tenant=_ctx,
        store=store,
        mark_expired=marked.append,
        correlation_id="corr-retention-0001",
    )
    assert (outcome.expired, outcome.failed) == (0, 1)
    assert marked == []
    assert store.audit_events(TENANT_A) == []


def test_retention_exactly_at_now_is_expired() -> None:
    store = CloudStore()
    row = _upload(TENANT_A, "zip/edge", days=0)
    outcome = sweep_expired_uploads(
        [row],
        now=NOW,
        storage=InMemoryStorageAdapter(),
        ctx_for_tenant=_ctx,
        store=store,
        mark_expired=lambda _row: None,
        correlation_id="corr-retention-0001",
    )
    assert outcome.expired == 1
