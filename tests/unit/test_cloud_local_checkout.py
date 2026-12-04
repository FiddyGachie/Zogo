"""Unit tests for the local_checkout adapter (task 30.1). Exhaustive suite: task 30.3."""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from zogo_cloud.providers import local_checkout as lc
from zogo_cloud.providers.local_checkout import (
    Disabled,
    LocalCheckoutAdapter,
    LocalCheckoutError,
    build_local_checkout,
)
from zogo_cloud.settings import CloudSettings, load_cloud_settings

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
SHA = "a" * 40


def _settings(root: Path, **updates: Any) -> CloudSettings:
    base = load_cloud_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT": str(root),
        }
    )
    return base.model_copy(update=updates) if updates else base


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "canary-Repo name"
    (root / "src").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n")
    (root / "README.md").write_bytes(b"hello\n")
    for env_path in (".env", ".env.local", ".env.example", "config/.env"):
        (root / env_path).write_text("SECRET=1\n")
    for directory in (".git", "node_modules", ".venv", "build", "__pycache__"):
        (root / directory).mkdir()
        (root / directory / "x.txt").write_text("x")
    return root


def _adapter(root: Path, **updates: Any) -> LocalCheckoutAdapter:
    return LocalCheckoutAdapter(_settings(root, **updates))


def _make_symlink(link: Path, target: Path, *, directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("OS denied symlink creation")


def _paths(tree: dict[str, Any]) -> list[str]:
    return [str(e["path"]) for e in tree["entries"]]


@pytest.mark.parametrize("env", ["staging", "production", "development", ""])
def test_constructor_raises_before_touching_file_system(
    env: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(_tree(tmp_path), env=env)
    touched: list[str] = []
    monkeypatch.setattr(Path, "resolve", lambda *a, **k: touched.append("resolve"))
    monkeypatch.setattr(os, "scandir", lambda *a, **k: touched.append("scandir"))
    with pytest.raises(LocalCheckoutError) as error:
        LocalCheckoutAdapter(settings)
    assert error.value.code == "provider_not_enabled"
    assert touched == []
    assert build_local_checkout(settings) == Disabled("not_local_env")


@pytest.mark.parametrize("env", ["local", "test"])
def test_enabled_in_local_and_test(env: str, tmp_path: Path) -> None:
    adapter = _adapter(_tree(tmp_path), env=env)
    assert adapter.provider_id == "local_checkout"
    assert adapter.canonical_name == "local/canary-Repo-name"


def test_missing_root_is_checkout_root_unavailable(tmp_path: Path) -> None:
    settings = _settings(_tree(tmp_path), local_checkout_root=str(tmp_path / "missing"))
    assert build_local_checkout(settings) == Disabled("checkout_root_unavailable")


def test_listing_excludes_env_and_generated_dirs_and_never_opens_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path)
    adapter = _adapter(root)
    opened: list[str] = []
    real_open: Callable[..., int] = os.open

    def counting_open(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", counting_open)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    assert sorted(_paths(tree)) == ["README.md", "src/app.py"]
    assert opened
    for path in opened:
        parts = {p.casefold() for p in Path(path).relative_to(root).parts}
        assert not any(p.startswith(".env") for p in parts)
        assert not parts & lc.EXCLUDED_DIRECTORY_NAMES
    assert "local_files_excluded" in tree["limitations"]
    counts = {
        o["category"]: o["count"] for o in tree["observations"] if o["reason"] == "local_excluded"
    }
    assert counts == {"env_file": 4, "directory": 5}
    assert all("path" not in o for o in tree["observations"] if o["reason"] == "local_excluded")
    assert str(root) not in repr(tree)
    assert "canary" not in repr(tree)


def test_read_blob_requires_listed_identifier_and_detects_change(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    adapter = _adapter(root)
    name = adapter.canonical_name
    with pytest.raises(LocalCheckoutError) as unlisted:
        _run(adapter.read_blob(name, SHA, "b" * 40))
    assert unlisted.value.reason == "unexpected_response"
    tree = _run(adapter.list_tree(name, SHA))
    entry = next(e for e in tree["entries"] if e["path"] == "README.md")
    assert _run(adapter.read_blob(name, SHA, entry["sha"])) == b"hello\n"
    assert entry["sha"] == lc.blob_sha(b"hello\n")
    (root / "README.md").write_bytes(b"changed\n")
    with pytest.raises(LocalCheckoutError) as changed:
        _run(adapter.read_blob(name, SHA, entry["sha"]))
    assert (changed.value.code, changed.value.reason) == (
        "git_provider_unavailable",
        "unexpected_response",
    )


def test_open_confined_rejects_traversal_and_excluded_paths(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    (tmp_path / "outside.txt").write_text("o")
    adapter = _adapter(root)
    for rel in (
        "../outside.txt",
        "src/../../outside.txt",
        "",
        "C:/x",
        "a\\b",
        "src//app.py",
        "NUL.txt",
        "trailing.",
        ".env",
        "config/.env",
        ".git/x.txt",
        "node_modules/x.txt",
    ):
        with pytest.raises(lc._Unsafe):
            adapter._open_confined(rel)


def test_ref_other_than_head_is_unresolved(tmp_path: Path) -> None:
    adapter = _adapter(_tree(tmp_path))
    for ref in ("../x", "main"):
        with pytest.raises(LocalCheckoutError) as error:
            _run(adapter.resolve_ref(adapter.canonical_name, ref))
        assert error.value.code == "assessment_commit_unresolved"


def test_resolve_head_uses_commit_resolver_seam(tmp_path: Path) -> None:
    class Resolver:
        def rev_parse_head(self, root: Path) -> str:
            return SHA

    adapter = LocalCheckoutAdapter(_settings(_tree(tmp_path)), Resolver())
    assert _run(adapter.resolve_ref(adapter.canonical_name, "HEAD")) == SHA
    repo = _run(adapter.get_repository(adapter.canonical_name))
    assert repo["visibility"] == "unknown" and repo["default_branch"] == "HEAD"
    with pytest.raises(LocalCheckoutError):
        _run(adapter.get_repository("local/other"))


def test_symlinks_to_outside_file_and_directory_are_skipped(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    _make_symlink(root / "link_file", outside / "secret.txt")
    _make_symlink(root / "link_dir", outside, directory=True)
    _make_symlink(root / "inside_link", root / "README.md")
    adapter = _adapter(root)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    assert sorted(_paths(tree)) == ["README.md", "src/app.py"]
    skipped = {o["path"] for o in tree["observations"] if o["reason"] == "symlink"}
    assert skipped == {"link_file", "link_dir", "inside_link"}


def test_file_swapped_for_link_between_list_and_read_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"hello\n")
    adapter = _adapter(root)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    entry = next(e for e in tree["entries"] if e["path"] == "README.md")
    (root / "README.md").unlink()
    _make_symlink(root / "README.md", outside)
    with pytest.raises(LocalCheckoutError) as error:
        _run(adapter.read_blob(adapter.canonical_name, SHA, entry["sha"]))
    assert error.value.reason == "unexpected_response"


requires_windows = pytest.mark.skipif(
    os.name != "nt", reason="directory junctions (mklink /J) exist only on Windows"
)


@pytest.fixture
def make_junction(request: pytest.FixtureRequest) -> Callable[[Path, Path], None]:
    def _make(link: Path, target: Path) -> None:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )
        # os.rmdir removes the junction itself and leaves the target untouched.
        request.addfinalizer(lambda: os.rmdir(link) if os.path.lexists(link) else None)

    return _make


def _record_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    real_open: Callable[..., int] = os.open

    def counting_open(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(os.path.normcase(os.fspath(path)))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", counting_open)
    return opened


def _outside_dir(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    (outside / "app.py").write_text("print('hi')\n")
    return outside


@requires_windows
def test_junction_to_outside_directory_is_skipped_and_not_traversed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_junction: Callable[[Path, Path], None],
) -> None:
    root = _tree(tmp_path)
    outside = _outside_dir(tmp_path)
    make_junction(root / "jlink", outside)
    assert lc.is_link_or_reparse(os.lstat(root / "jlink"), str(root / "jlink"))
    adapter = _adapter(root)
    opened = _record_opens(monkeypatch)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    assert sorted(_paths(tree)) == ["README.md", "src/app.py"]
    skipped = {o["path"] for o in tree["observations"] if o["reason"] == "symlink"}
    assert skipped == {"jlink"}
    assert opened
    outside_cf = os.path.normcase(str(outside))
    assert not any(p.startswith(outside_cf) or "jlink" in p for p in opened)
    assert (outside / "secret.txt").exists()


@requires_windows
def test_junction_to_directory_inside_root_is_also_not_followed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_junction: Callable[[Path, Path], None],
) -> None:
    # R30.6: a junction is a link that is not followed, wherever it points.
    root = _tree(tmp_path)
    make_junction(root / "alias", root / "src")
    adapter = _adapter(root)
    opened = _record_opens(monkeypatch)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    assert sorted(_paths(tree)) == ["README.md", "src/app.py"]
    skipped = {o["path"] for o in tree["observations"] if o["reason"] == "symlink"}
    assert skipped == {"alias"}
    assert not any("alias" in p for p in opened)
    with pytest.raises(lc._Unsafe) as direct:
        adapter._open_confined("alias/app.py")
    assert direct.value.reason == "symlink"


@requires_windows
def test_directory_swapped_for_junction_between_list_and_read_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_junction: Callable[[Path, Path], None],
) -> None:
    root = _tree(tmp_path)
    outside = _outside_dir(tmp_path)  # holds app.py with the same bytes as src/app.py
    adapter = _adapter(root)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    entry = next(e for e in tree["entries"] if e["path"] == "src/app.py")
    shutil.rmtree(root / "src")
    make_junction(root / "src", outside)
    opened = _record_opens(monkeypatch)
    with pytest.raises(LocalCheckoutError) as error:
        _run(adapter.read_blob(adapter.canonical_name, SHA, entry["sha"]))
    assert (error.value.code, error.value.reason) == (
        "git_provider_unavailable",
        "unexpected_response",
    )
    assert opened == []
    assert (outside / "app.py").read_text() == "print('hi')\n"


def test_caps_size_count_depth_binary_submodule(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    (root / "big.txt").write_bytes(b"x" * 2048)
    (root / "bin.dat").write_bytes(b"a\0b")
    sub = root / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: elsewhere")
    (sub / "f.txt").write_text("f")
    deep = root / "d1" / "d2" / "d3" / "d4" / "d5"
    deep.mkdir(parents=True)
    (deep / "deep.txt").write_text("d")
    adapter = _adapter(root, max_file_bytes=1024, local_checkout_max_depth=4)
    tree = _run(adapter.list_tree(adapter.canonical_name, SHA))
    reasons = {str(o["path"]): o["reason"] for o in tree["observations"] if "path" in o}
    assert reasons["big.txt"] == "too_large"
    assert reasons["bin.dat"] == "binary"
    assert reasons["sub"] == "submodule"
    assert reasons["d1/d2/d3/d4/d5"] == "unsafe_path"
    assert "sub/f.txt" not in _paths(tree) and "d1/d2/d3/d4/d5/deep.txt" not in _paths(tree)

    with pytest.raises(LocalCheckoutError) as count:
        _run(_adapter(root, max_files=2).list_tree(adapter.canonical_name, SHA))
    assert count.value.code == "repository_too_large"
    with pytest.raises(LocalCheckoutError) as size:
        _run(_adapter(root, max_repo_bytes=10).list_tree(adapter.canonical_name, SHA))
    assert size.value.code == "repository_too_large"


def test_module_has_no_write_method_or_subprocess() -> None:
    source = Path(lc.__file__).read_text(encoding="utf-8")
    assert "import subprocess" not in source and "from subprocess" not in source
    for name in ("create_issue", "write", "delete", "put", "post"):
        assert not hasattr(LocalCheckoutAdapter, name)
