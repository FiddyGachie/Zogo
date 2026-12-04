"""Read-only adapter for the local working copy (development only, R30).

The adapter reads one server-configured root, never follows links, never lists or opens a
Local_Checkout_Exclusion and never returns an absolute path. It has no write method, makes no
network request and starts no subprocess. The commit lookup is a typed seam
(``CommitResolver``) that ``providers/local_checkout_git.py`` fills in (task 30.2).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from zogo_cloud.exclusions import (
    EXCLUDED_DIRECTORY_NAMES as EXCLUDED_DIRECTORY_NAMES,  # re-exported for callers and tests
)
from zogo_cloud.exclusions import exclusion_category as exclusion_category
from zogo_cloud.exclusions import unsafe_segment as unsafe_segment

if TYPE_CHECKING:
    from zogo_cloud.settings import CloudSettings

LOCAL_ENVIRONMENTS = frozenset({"local", "test"})
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_NAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]")
_BINARY_PROBE_BYTES = 8000
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_O_FLAGS = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
_HEAD = "HEAD"


class LocalCheckoutError(ValueError):
    """Carries only a stable error code (and optional reason); never a path."""

    def __init__(self, code: str, reason: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.reason = reason


class _Unsafe(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CommitResolver(Protocol):
    """Seam for ``local_checkout_git.py``: returns the 40-hex ``HEAD`` commit of ``root``."""

    def rev_parse_head(self, root: Path) -> str: ...


@dataclass(frozen=True)
class WorkingTreeState:
    """``dirty`` is ``None`` when ``git status`` failed; the count never names a path."""

    dirty: bool | None
    changed_count: int | None


@dataclass(frozen=True)
class Disabled:
    reason: str  # "not_local_env" or "checkout_root_unavailable"


def is_local_environment(env: str) -> bool:
    return env in LOCAL_ENVIRONMENTS


def is_link_or_reparse(st: os.stat_result, path: str) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(st, "st_file_attributes", 0) & _REPARSE_FLAG:
        return True
    return os.path.isjunction(path)


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def _find_git_ancestor(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if os.path.lexists(candidate / ".git"):
            return candidate
    return None


def _resolve_root(settings: CloudSettings) -> Path | None:
    try:
        if settings.local_checkout_root:
            root = Path(settings.local_checkout_root).resolve(strict=True)
        else:
            found = _find_git_ancestor(Path.cwd().resolve())
            if found is None:
                return None
            root = found.resolve(strict=True)
    except OSError:
        return None
    return root if root.is_dir() else None


def canonical_name_for(root: Path) -> str:
    base = _NAME_UNSAFE_RE.sub("-", root.name)[:100] or "checkout"
    return f"local/{base}"


def build_local_checkout(
    settings: CloudSettings, commit_resolver: CommitResolver | None = None
) -> LocalCheckoutAdapter | Disabled:
    if not is_local_environment(settings.env):
        return Disabled("not_local_env")
    try:
        return LocalCheckoutAdapter(settings, commit_resolver)
    except LocalCheckoutError:
        return Disabled("checkout_root_unavailable")


class LocalCheckoutAdapter:
    provider_id = "local_checkout"

    def __init__(
        self, settings: CloudSettings, commit_resolver: CommitResolver | None = None
    ) -> None:
        # Environment gate first: nothing below touches the file system when it fails (R30.12).
        if not is_local_environment(settings.env):
            raise LocalCheckoutError("provider_not_enabled")
        root = _resolve_root(settings)
        if root is None:
            raise LocalCheckoutError("checkout_root_unavailable")
        self._root = root
        self._root_cf = os.path.normcase(str(root))
        self._canonical_name = canonical_name_for(root)
        self._max_depth = settings.local_checkout_max_depth
        self._max_files = settings.max_files
        self._max_file_bytes = settings.max_file_bytes
        self._max_repo_bytes = settings.max_repo_bytes
        self._commit_resolver = commit_resolver
        self._blob_index: dict[str, str] = {}

    @property
    def canonical_name(self) -> str:
        return self._canonical_name

    # ---- Git_Provider_Adapter (read-only) ---------------------------------------------------

    async def get_repository(self, full_name: str) -> dict[str, object]:
        self._require_name(full_name)
        return {
            "full_name": self._canonical_name,
            "default_branch": _HEAD,
            "visibility": "unknown",
        }

    async def resolve_ref(self, full_name: str, ref: str) -> str:
        self._require_name(full_name)
        if ref != _HEAD or self._commit_resolver is None:
            raise LocalCheckoutError("assessment_commit_unresolved")
        try:
            sha = await asyncio.to_thread(self._commit_resolver.rev_parse_head, self._root)
        except LocalCheckoutError:
            raise
        except Exception as exc:
            raise LocalCheckoutError("assessment_commit_unresolved") from exc
        if not _COMMIT_RE.match(sha):
            raise LocalCheckoutError("assessment_commit_unresolved")
        return sha

    async def working_tree_state(self, full_name: str) -> WorkingTreeState:
        """Dirty flag for the Snapshot (R30.9); ``None`` when it cannot be determined."""
        self._require_name(full_name)
        probe = getattr(self._commit_resolver, "working_tree_state", None)
        if probe is None:
            return WorkingTreeState(None, None)
        try:
            state = await asyncio.to_thread(probe, self._root)
        except Exception:
            return WorkingTreeState(None, None)
        if not isinstance(state, WorkingTreeState):
            return WorkingTreeState(None, None)
        return state

    async def confirm_head_unchanged(self, full_name: str, commit_sha: str) -> None:
        """Re-read ``HEAD`` after the tree and blob reads; a change fails ingest (R30.8)."""
        if await self.resolve_ref(full_name, _HEAD) != commit_sha:
            raise LocalCheckoutError("assessment_commit_unresolved")

    async def list_tree(self, full_name: str, commit_sha: str) -> dict[str, object]:
        self._require_name(full_name)
        if not _COMMIT_RE.match(commit_sha):
            raise LocalCheckoutError("assessment_commit_unresolved")
        return await asyncio.to_thread(self._list_tree_sync)

    async def read_blob(self, full_name: str, commit_sha: str, blob_sha_value: str) -> bytes:
        self._require_name(full_name)
        rel = self._blob_index.get(blob_sha_value)
        if rel is None:
            raise LocalCheckoutError("git_provider_unavailable", "unexpected_response")
        return await asyncio.to_thread(self._read_blob_sync, rel, blob_sha_value)

    async def find_issues_by_marker(self, full_name: str, marker: str) -> list[dict[str, object]]:
        return []

    async def get_issue(self, full_name: str, issue_number: int) -> dict[str, object]:
        raise LocalCheckoutError("repository_not_accessible")

    async def get_rate_limit(self) -> dict[str, object]:
        return {"remaining": None, "limit": None}

    # ---- internals --------------------------------------------------------------------------

    def _require_name(self, full_name: str) -> None:
        if full_name != self._canonical_name:
            raise LocalCheckoutError("repository_not_accessible")

    def _read_blob_sync(self, rel: str, expected: str) -> bytes:
        try:
            data = self._open_confined(rel)
        except (_Unsafe, OSError) as exc:
            raise LocalCheckoutError("git_provider_unavailable", "unexpected_response") from exc
        if blob_sha(data) != expected:
            raise LocalCheckoutError("git_provider_unavailable", "unexpected_response")
        return data

    def _list_tree_sync(self) -> dict[str, object]:
        entries: list[dict[str, object]] = []
        skipped: list[dict[str, object]] = []
        excluded = {"env_file": 0, "directory": 0}
        index: dict[str, str] = {}
        total_bytes = 0
        stack: list[tuple[str, int]] = [("", 0)]
        while stack:
            rel_dir, depth = stack.pop()
            directory = self._root.joinpath(*rel_dir.split("/")) if rel_dir else self._root
            try:
                with os.scandir(directory) as it:
                    children = sorted(it, key=lambda e: e.name.casefold())
            except OSError as exc:
                if not rel_dir:
                    raise LocalCheckoutError("git_provider_unavailable") from exc
                skipped.append({"path": rel_dir, "reason": "unsafe_path"})
                continue
            for entry in children:
                rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    category = exclusion_category(entry.name, is_dir=is_dir)
                    if category is not None:  # before any stat, open or count
                        excluded[category] += 1
                        continue
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    skipped.append({"path": rel, "reason": "unsafe_path"})
                    continue
                if is_link_or_reparse(st, entry.path):
                    skipped.append({"path": rel, "reason": "symlink"})
                    continue
                if unsafe_segment(entry.name):
                    skipped.append({"path": rel, "reason": "unsafe_path"})
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if os.path.lexists(os.path.join(entry.path, ".git")):
                        skipped.append({"path": rel, "reason": "submodule"})
                    elif depth + 1 > self._max_depth:
                        skipped.append({"path": rel, "reason": "unsafe_path"})
                    else:
                        stack.append((rel, depth + 1))
                    continue
                if not stat.S_ISREG(st.st_mode):
                    skipped.append({"path": rel, "reason": "unsafe_path"})
                    continue
                if st.st_size > self._max_file_bytes:
                    skipped.append({"path": rel, "reason": "too_large"})
                    continue
                total_bytes += st.st_size
                if len(entries) + 1 > self._max_files or total_bytes > self._max_repo_bytes:
                    raise LocalCheckoutError("repository_too_large")
                try:
                    data = self._open_confined(rel)
                except _Unsafe as exc:
                    total_bytes -= st.st_size
                    skipped.append({"path": rel, "reason": exc.reason})
                    continue
                except OSError:
                    total_bytes -= st.st_size
                    skipped.append({"path": rel, "reason": "unsafe_path"})
                    continue
                if b"\0" in data[:_BINARY_PROBE_BYTES]:
                    total_bytes -= st.st_size
                    skipped.append({"path": rel, "reason": "binary"})
                    continue
                digest = blob_sha(data)
                index[digest] = rel
                entries.append(
                    {
                        "path": rel,
                        "mode": "100755" if st.st_mode & 0o111 else "100644",
                        "sha": digest,
                    }
                )
        entries.sort(key=lambda item: str(item["path"]))
        skipped.sort(key=lambda item: (str(item["path"]), str(item["reason"])))
        self._blob_index = index
        observations: list[dict[str, object]] = [
            {"kind": "file_skipped", "reason": item["reason"], "path": item["path"]}
            for item in skipped
        ]
        observations.extend(
            {
                "kind": "file_skipped",
                "reason": "local_excluded",
                "category": category,
                "count": count,
            }
            for category, count in excluded.items()
            if count
        )
        return {
            "truncated": False,
            "entries": entries,
            "observations": observations,
            "limitations": ["local_files_excluded"],
        }

    def _open_confined(self, rel: str) -> bytes:
        """Read one file below the root, re-checking every confinement rule at open time."""
        segments = rel.split("/")
        if not rel or len(segments) > self._max_depth + 1:
            raise _Unsafe("unsafe_path")
        current = self._root
        last = len(segments) - 1
        for position, segment in enumerate(segments):
            if unsafe_segment(segment):
                raise _Unsafe("unsafe_path")
            current = current / segment
            category = exclusion_category(segment, is_dir=position != last)
            if category is not None:
                raise _Unsafe("unsafe_path")  # exclusions hold at open time too
            try:
                st = os.lstat(current)
            except OSError as exc:
                raise _Unsafe("unsafe_path") from exc
            if is_link_or_reparse(st, str(current)):
                raise _Unsafe("symlink")
            if position != last and not stat.S_ISDIR(st.st_mode):
                raise _Unsafe("unsafe_path")
        if not stat.S_ISREG(st.st_mode):
            raise _Unsafe("unsafe_path")
        fd = os.open(current, _O_FLAGS)
        try:
            opened = os.fstat(fd)
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_dev != st.st_dev
                or opened.st_ino != st.st_ino
            ):
                raise _Unsafe("unsafe_path")
            real_cf = os.path.normcase(os.path.realpath(current))
            try:
                inside = os.path.commonpath([self._root_cf, real_cf]) == self._root_cf
            except ValueError:
                inside = False
            if not inside:
                raise _Unsafe("unsafe_path")
            chunks: list[bytes] = []
            remaining = self._max_file_bytes + 1
            while remaining > 0:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
        finally:
            os.close(fd)
        data = b"".join(chunks)
        if len(data) > self._max_file_bytes:
            raise _Unsafe("too_large")
        return data
