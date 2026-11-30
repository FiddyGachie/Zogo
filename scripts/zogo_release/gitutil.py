from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Iterable


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def diff_name_status(repo: Path, base: str, head: str = "HEAD") -> list[tuple[str, str]]:
    result = _git(repo, "diff", "--name-status", "--no-renames", base, head)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git diff failed")
    changes: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) >= 2:
            changes.append((fields[0], fields[-1]))
    return changes


def cat_file_exists(repo: Path, revision: str) -> bool:
    return _git(repo, "cat-file", "-e", revision).returncode == 0


def is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    return _git(repo, "merge-base", "--is-ancestor", ancestor, descendant).returncode == 0


def status_porcelain(repo: Path) -> list[tuple[str, str]]:
    result = _git(repo, "status", "--porcelain=v1", "-z")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git status failed")
    changes: list[tuple[str, str]] = []
    for entry in result.stdout.split("\0"):
        if len(entry) < 4:
            continue
        status = entry[:2].strip() or "?"
        path = entry[3:]
        changes.append((status, path))
    return changes


def diff_name_only(repo: Path, base: str, head: str) -> list[str]:
    result = _git(repo, "diff", "--name-only", base, head)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git diff failed")
    return [line for line in result.stdout.splitlines() if line]


def head_sha(repo: Path) -> str:
    result = _git(repo, "rev-parse", "HEAD")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git rev-parse failed")
    return result.stdout.strip()
