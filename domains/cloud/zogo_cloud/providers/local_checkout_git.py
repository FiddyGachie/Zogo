"""The only Cloud module that starts a process: ``git rev-parse HEAD`` and ``git status`` (R30.8).

Exactly two argument lists run, never through a shell, in the Local_Checkout_Root, with an
environment that holds only ``PATH``, ``SYSTEMROOT`` (Windows) and ``GIT_OPTIONAL_LOCKS=0``.
Output is capped at 1 MiB. The status output is reduced to a boolean and a count; no path it
printed is kept. Every failure of the commit lookup is ``assessment_commit_unresolved``.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .local_checkout import LocalCheckoutError, WorkingTreeState

GIT_OUTPUT_CAP_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 20
_COMMIT_LINE_RE = re.compile(rb"^[0-9a-f]{40}\n$")
_UNRESOLVED = "assessment_commit_unresolved"
_ARGV_REV_PARSE: tuple[str, ...] = ("git", "rev-parse", "HEAD")
_ARGV_STATUS: tuple[str, ...] = (
    "git",
    "status",
    "--porcelain=v1",
    "-z",
    "--untracked-files=normal",
)

# (argv, cwd, env, timeout_seconds) -> (exit_code, stdout). Raises ``subprocess.TimeoutExpired``,
# ``OSError`` (missing executable) or ``_OutputTooLarge``. Tests may substitute a fake.
GitRunner = Callable[[Sequence[str], Path, Mapping[str, str], float], tuple[int, bytes]]


class _OutputTooLarge(Exception):
    pass


def scrubbed_environment() -> dict[str, str]:
    """No inherited ``GIT_*`` variable, credential, proxy or home directory."""
    env = {"PATH": os.environ.get("PATH", ""), "GIT_OPTIONAL_LOCKS": "0"}
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    return env


def _run_git(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
) -> tuple[int, bytes]:
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, shell=False
        list(argv),
        cwd=cwd,
        env=dict(env),
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    chunks: list[bytes] = []
    state = {"size": 0, "over": False}

    def pump() -> None:
        stream = proc.stdout
        if stream is None:
            return
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return
            state["size"] += len(chunk)
            if state["size"] > GIT_OUTPUT_CAP_BYTES:
                state["over"] = True
                proc.kill()
                return
            chunks.append(chunk)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    finally:
        reader.join(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
    if state["over"]:
        raise _OutputTooLarge
    return proc.returncode, b"".join(chunks)


def parse_porcelain_z(output: bytes) -> int:
    """Count the entries of ``git status --porcelain=v1 -z``; paths are not retained."""
    tokens = output.split(b"\0")
    if tokens and tokens[-1] == b"":
        tokens.pop()
    count = 0
    skip_origin = False
    for token in tokens:
        if skip_origin:  # the origin path that follows a rename or copy entry
            skip_origin = False
            continue
        if len(token) < 4:
            raise ValueError("porcelain")
        count += 1
        skip_origin = token[0:1] in {b"R", b"C"} or token[1:2] in {b"R", b"C"}
    return count


class GitCommitResolver:
    """Implements ``CommitResolver`` and the working-tree probe for ``LocalCheckoutAdapter``."""

    def __init__(
        self, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, runner: GitRunner | None = None
    ) -> None:
        self._timeout = float(timeout_seconds)
        self._runner: GitRunner = runner or _run_git

    def _run(self, argv: Sequence[str], root: Path) -> bytes | None:
        """Return stdout on exit code 0, else ``None`` (missing git, timeout, cap, failure)."""
        try:
            code, out = self._runner(argv, root, scrubbed_environment(), self._timeout)
        except (OSError, subprocess.TimeoutExpired, _OutputTooLarge):
            return None
        return out if code == 0 else None

    def rev_parse_head(self, root: Path) -> str:
        out = self._run(_ARGV_REV_PARSE, root)
        if out is None or not _COMMIT_LINE_RE.match(out):
            raise LocalCheckoutError(_UNRESOLVED)
        return out[:40].decode("ascii")

    def working_tree_state(self, root: Path) -> WorkingTreeState:
        out = self._run(_ARGV_STATUS, root)
        if out is None:
            return WorkingTreeState(None, None)
        try:
            count = parse_porcelain_z(out)
        except ValueError:
            return WorkingTreeState(None, None)
        return WorkingTreeState(count > 0, count)
