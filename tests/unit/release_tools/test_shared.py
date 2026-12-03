from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.zogo_release.exitcodes import Exit, combine
from scripts.zogo_release.gitutil import diff_name_status, head_sha
from scripts.zogo_release.jsonio import MalformedInput, read_json, write_json
from scripts.zogo_release.textnorm import normalise_text


def test_combine() -> None:
    assert combine([Exit.OK, Exit.FAILED]) == Exit.FAILED
    assert combine([Exit.FAILED, Exit.USAGE]) == Exit.USAGE
    assert combine([]) == Exit.OK


def test_write_json_deterministic(tmp_path: Path) -> None:
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    value = {"b": 2, "a": 1}
    write_json(first, value)
    write_json(second, value)
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes().endswith(b"\n")
    assert json.loads(first.read_text(encoding="utf-8")) == value


def test_read_json_malformed(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{", encoding="utf-8")
    try:
        read_json(path)
    except MalformedInput:
        pass
    else:
        raise AssertionError("MalformedInput was not raised")


def test_normalise_text() -> None:
    assert normalise_text("a\r\nb\rcafe\u0301") == "a\nb\ncafé"


def test_gitutil_against_temp_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Test"],
        check=True,
    )
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "initial"], check=True)
    base = head_sha(tmp_path)
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "b.txt"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "second"], check=True)
    assert diff_name_status(tmp_path, base) == [("A", "b.txt")]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def test_gitutil_ancestor_cat_file_and_status(tmp_path: Path) -> None:
    from scripts.zogo_release.gitutil import cat_file_exists, is_ancestor, status_porcelain

    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-qm", "one")
    first = head_sha(tmp_path)
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    _git(tmp_path, "add", "b.txt")
    _git(tmp_path, "commit", "-qm", "two")
    second = head_sha(tmp_path)

    assert cat_file_exists(tmp_path, first)
    assert not cat_file_exists(tmp_path, "0" * 40)
    assert is_ancestor(tmp_path, first, second)
    assert not is_ancestor(tmp_path, second, first)

    (tmp_path / "c.txt").write_text("c", encoding="utf-8")
    assert status_porcelain(tmp_path) == [("??", "c.txt")]
