"""Tests for ``providers/local_checkout_git.py`` (R30.8, R30.9, R30.13) and the K2 boundary rule."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

import pytest
from zogo_cloud.evidence.limitations import derive_limitations
from zogo_cloud.models import ProvenanceRecord, Snapshot
from zogo_cloud.providers import local_checkout_git as lcg
from zogo_cloud.providers.local_checkout import (
    LocalCheckoutAdapter,
    LocalCheckoutError,
    WorkingTreeState,
)
from zogo_cloud.providers.local_checkout_git import GitCommitResolver
from zogo_cloud.report.projection import (
    local_checkout_evidence_source,
    local_checkout_scope_statement,
)
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_cloud.store import CloudStore

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git executable not available")
_ROOT = Path(__file__).resolve().parents[2]


def _git(root: Path, *args: str) -> None:
    assert GIT is not None
    subprocess.run(  # noqa: S603
        [
            GIT,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.test",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    _git(root, "add", "a.txt")
    _git(root, "commit", "-q", "-m", "one")
    return root


# ---- real git -------------------------------------------------------------------------------


@needs_git
def test_rev_parse_and_clean_tree(repo: Path) -> None:
    resolver = GitCommitResolver()
    sha = resolver.rev_parse_head(repo)
    assert len(sha) == 40 and sha == sha.lower()
    assert resolver.working_tree_state(repo) == WorkingTreeState(False, 0)


@needs_git
def test_modified_and_untracked_files_make_tree_dirty(repo: Path) -> None:
    resolver = GitCommitResolver()
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    assert resolver.working_tree_state(repo) == WorkingTreeState(True, 1)
    (repo / "new.txt").write_text("x", encoding="utf-8")
    assert resolver.working_tree_state(repo) == WorkingTreeState(True, 2)


@needs_git
def test_untracked_file_alone_is_dirty_and_ignored_file_is_not(repo: Path) -> None:
    resolver = GitCommitResolver()
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "-m", "ignore")
    (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    assert resolver.working_tree_state(repo).dirty is False
    (repo / "untracked.txt").write_text("x", encoding="utf-8")
    assert resolver.working_tree_state(repo) == WorkingTreeState(True, 1)


@needs_git
def test_renamed_entry_counts_once(repo: Path) -> None:
    _git(repo, "mv", "a.txt", "b.txt")
    assert GitCommitResolver().working_tree_state(repo) == WorkingTreeState(True, 1)


@needs_git
def test_head_moves_after_commit_and_adapter_detects_it(repo: Path) -> None:
    settings = _settings(repo)
    adapter = LocalCheckoutAdapter(settings, GitCommitResolver())
    name = adapter.canonical_name
    first = asyncio.run(adapter.resolve_ref(name, "HEAD"))
    asyncio.run(adapter.confirm_head_unchanged(name, first))
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "two")
    with pytest.raises(LocalCheckoutError) as info:
        asyncio.run(adapter.confirm_head_unchanged(name, first))
    assert info.value.code == "assessment_commit_unresolved"


@needs_git
def test_adapter_reports_working_tree_state(repo: Path) -> None:
    adapter = LocalCheckoutAdapter(_settings(repo), GitCommitResolver())
    assert asyncio.run(adapter.working_tree_state(adapter.canonical_name)).dirty is False
    (repo / "x.txt").write_text("x", encoding="utf-8")
    assert asyncio.run(adapter.working_tree_state(adapter.canonical_name)).dirty is True


def test_root_that_is_not_a_repository(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(LocalCheckoutError) as info:
        GitCommitResolver().rev_parse_head(plain)
    assert info.value.code == "assessment_commit_unresolved"
    assert GitCommitResolver().working_tree_state(plain) == WorkingTreeState(None, None)


@needs_git
def test_missing_git_executable_via_path_override(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    resolver = GitCommitResolver()
    with pytest.raises(LocalCheckoutError) as info:
        resolver.rev_parse_head(repo)
    assert info.value.code == "assessment_commit_unresolved"
    assert resolver.working_tree_state(repo) == WorkingTreeState(None, None)


# ---- fake runner: argv, environment, cap, timeout --------------------------------------------


class _Recorder:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.calls: list[tuple[tuple[str, ...], Path, dict[str, str], float]] = []

    def __call__(
        self, argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
    ) -> tuple[int, bytes]:
        self.calls.append((tuple(argv), cwd, dict(env), timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        assert isinstance(reply, tuple)
        return reply


def test_exact_argv_cwd_timeout_and_minimal_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    sha = "a" * 40
    runner = _Recorder([(0, f"{sha}\n".encode()), (0, b"")])
    resolver = GitCommitResolver(7, runner)
    assert resolver.rev_parse_head(tmp_path) == sha
    assert resolver.working_tree_state(tmp_path) == WorkingTreeState(False, 0)
    assert [call[0] for call in runner.calls] == [
        ("git", "rev-parse", "HEAD"),
        ("git", "status", "--porcelain=v1", "-z", "--untracked-files=normal"),
    ]
    for _, cwd, env, timeout in runner.calls:
        assert cwd == tmp_path and timeout == 7.0
        assert set(env) <= {"PATH", "SYSTEMROOT", "GIT_OPTIONAL_LOCKS"}
        assert env["GIT_OPTIONAL_LOCKS"] == "0"


@pytest.mark.parametrize(
    "reply",
    [
        (0, b"abc\n"),
        (0, b"A" * 40 + b"\n"),
        (0, b"a" * 40),
        (0, b"a" * 40 + b"\nextra\n"),
        (1, b"a" * 40 + b"\n"),
        subprocess.TimeoutExpired("git", 1),
        FileNotFoundError("git"),
        lcg._OutputTooLarge(),
    ],
)
def test_invalid_commit_output_or_failure_is_unresolved(reply: Any, tmp_path: Path) -> None:
    with pytest.raises(LocalCheckoutError) as info:
        GitCommitResolver(1, _Recorder([reply])).rev_parse_head(tmp_path)
    assert info.value.code == "assessment_commit_unresolved"


@pytest.mark.parametrize(
    "reply",
    [subprocess.TimeoutExpired("git", 1), lcg._OutputTooLarge(), (128, b""), (0, b"x\0")],
)
def test_status_failure_gives_unknown_state(reply: Any, tmp_path: Path) -> None:
    state = GitCommitResolver(1, _Recorder([reply])).working_tree_state(tmp_path)
    assert state == WorkingTreeState(None, None)


def test_status_output_is_reduced_to_boolean_and_count(tmp_path: Path) -> None:
    out = b" M secret/path.py\0?? other.txt\0R  new.txt\0old.txt\0"
    state = GitCommitResolver(1, _Recorder([(0, out)])).working_tree_state(tmp_path)
    assert state == WorkingTreeState(True, 3)
    assert "secret" not in repr(state)


@needs_git
def test_real_runner_enforces_output_cap(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lcg, "GIT_OUTPUT_CAP_BYTES", 8)
    (repo / "some_long_untracked_file_name.txt").write_text("x", encoding="utf-8")
    assert GitCommitResolver().working_tree_state(repo) == WorkingTreeState(None, None)
    with pytest.raises(LocalCheckoutError):
        GitCommitResolver().rev_parse_head(repo)


# ---- Snapshot, Limitation, provenance, scope statement ---------------------------------------


def test_snapshot_provenance_and_store_fields(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    snapshot = Snapshot(
        snapshot_id=uuid4(),
        repository_id=uuid4(),
        mission_id=uuid4(),
        commit_sha="b" * 40,
        as_of=datetime.now(UTC),
        catalog_version="1",
        scoring_version="1",
        working_tree_dirty=None,
    )
    assert snapshot.working_tree_dirty is None
    fields = ProvenanceRecord.model_fields
    assert fields["working_tree"].default is False
    store = CloudStore()
    tenant, snap = uuid4(), uuid4()
    store.set_working_tree_dirty(tenant, snap, True)
    assert store.working_tree_dirty(tenant, snap) is True
    with pytest.raises(KeyError):
        store.working_tree_dirty(uuid4(), snap)  # other tenant cannot read it


@pytest.mark.parametrize(("value", "present"), [(True, True), (None, True), (False, False)])
def test_working_tree_dirty_limitation(value: bool | None, present: bool) -> None:
    codes = {item["code"] for item in derive_limitations({"working_tree_dirty": value})}
    assert ("working_tree_dirty" in codes) is present
    assert "working_tree_dirty" not in {item["code"] for item in derive_limitations({})}


def test_evidence_source_and_scope_statement() -> None:
    sha = "0123456789abcdef" * 2 + "01234567"
    assert local_checkout_evidence_source("local/x", sha) == f"git:local_checkout:local/x@{sha}"
    text = local_checkout_scope_statement(sha, True)
    assert "local_checkout" in text and sha[:12] in text and sha not in text
    assert "working_tree_dirty: true" in text
    assert "working_tree_dirty: false" in local_checkout_scope_statement(sha, False)
    assert "working_tree_dirty: unknown" in local_checkout_scope_statement(sha, None)


# ---- K2 boundary rule ------------------------------------------------------------------------


def _vw() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "validate_workspace_k2", _ROOT / "scripts" / "validate_workspace.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cloud_ws(root: Path, allowlist: str) -> Path:
    cloud = root / "apps" / "zogo-cloud" / "domain" / "zogo_cloud"
    (cloud / "providers").mkdir(parents=True)
    (root / "apps/zogo-cloud/domain/pyproject.toml").write_text(
        '[project]\nname = "zogo-cloud"\n'
        '[project.entry-points."zogo.apps"]\n'
        'cloud = "zogo_cloud.app:get_app"\n',
        encoding="utf-8",
    )
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "cloud_core_allowlist.txt").write_text(
        "skeleton/migrations/versions/cloud_security_0001.py\n", encoding="utf-8"
    )
    (scripts / "cloud_fenced_tx_allowlist.txt").write_text("", encoding="utf-8")
    (scripts / "cloud_subprocess_allowlist.txt").write_text(allowlist, encoding="utf-8")
    return root


_GIT_MODULE = (
    "import subprocess\n"
    "A = ('git', 'rev-parse', 'HEAD')\n"
    "B = ('git', 'status', '--porcelain=v1', '-z', '--untracked-files=normal')\n"
    "def run(a):\n    return subprocess.Popen(list(a), shell=False)\n"
)
_ALLOW = "apps/zogo-cloud/domain/zogo_cloud/providers/local_checkout_git.py\n"


def test_only_local_checkout_git_may_import_subprocess(tmp_path: Path) -> None:
    vw = _vw()
    root = _cloud_ws(tmp_path, _ALLOW)
    providers = root / "apps/zogo-cloud/domain/zogo_cloud/providers"
    (providers / "local_checkout_git.py").write_text(_GIT_MODULE, encoding="utf-8")
    assert vw.check_cloud_boundaries(root) == []
    (providers / "other.py").write_text("import subprocess\n", encoding="utf-8")
    (providers / "third.py").write_text("from subprocess import run\n", encoding="utf-8")
    errors = vw.check_cloud_boundaries(root)
    assert any("providers/other.py" in e and "subprocess" in e for e in errors)
    assert any("providers/third.py" in e and "subprocess" in e for e in errors)
    assert not any("local_checkout_git.py" in e for e in errors)


def test_subprocess_is_rejected_when_allowlist_is_empty_or_names_another_file(
    tmp_path: Path,
) -> None:
    vw = _vw()
    root = _cloud_ws(tmp_path, "apps/zogo-cloud/domain/zogo_cloud/providers/other.py\n")
    providers = root / "apps/zogo-cloud/domain/zogo_cloud/providers"
    (providers / "local_checkout_git.py").write_text(_GIT_MODULE, encoding="utf-8")
    errors = vw.check_cloud_boundaries(root)
    assert any("cloud_subprocess_allowlist.txt: invalid path" in e for e in errors)
    assert any("local_checkout_git.py" in e and "subprocess" in e for e in errors)


@pytest.mark.parametrize(
    "extra",
    [
        "def bad():\n    subprocess.run(['git', 'log'], shell=False)\n",
        "def bad():\n    subprocess.run(['git', 'rev-parse', 'HEAD'], shell=True)\n",
        "def bad(x):\n    subprocess.run(['git', x], shell=False)\n",
    ],
)
def test_git_module_rejects_other_argv_and_shell(tmp_path: Path, extra: str) -> None:
    vw = _vw()
    root = _cloud_ws(tmp_path, _ALLOW)
    providers = root / "apps/zogo-cloud/domain/zogo_cloud/providers"
    (providers / "local_checkout_git.py").write_text(_GIT_MODULE + extra, encoding="utf-8")
    assert any("[C14]" in e for e in vw.check_cloud_boundaries(root))


def _settings(root: Path) -> CloudSettings:
    return load_cloud_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": base64.b64encode(
                b"zogo-test-fingerprint-key-value-32"
            ).decode("ascii"),
            "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT": str(root),
        }
    )
