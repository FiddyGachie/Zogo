"""Every UPDATE of platform.mission must bump ``version`` by one (trigger trg_version_bump).

Offline: a source scan plus recording-session tests for the two repositories that missed it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from mission_core.domain.models import MissionState
from mission_core.repositories.reconcile_tx import SqlCancelTx, SqlReconcileTx

ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS = (
    "skeleton/packages",
    "skeleton/api",
    "skeleton/worker",
    *(p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "apps").glob("*/domain"))),
)
UPDATE_RE = re.compile(r"UPDATE\s+platform\.mission\b(?!_)", re.IGNORECASE)
BUMP_RE = re.compile(r"version\s*=\s*version\s*\+\s*1", re.IGNORECASE)
LITERAL_JOIN_RE = re.compile(r'"\s*\n\s*(?:\+\s*)?"')


def _statement_texts(source: str) -> list[str]:
    """Return the text following each UPDATE, up to the end of its string expression."""
    joined = LITERAL_JOIN_RE.sub("", source)
    return [joined[m.start() : m.start() + 600] for m in UPDATE_RE.finditer(joined)]


def test_every_mission_update_in_source_bumps_version() -> None:
    offenders: list[str] = []
    checked = 0
    for name in SCAN_DIRS:
        for path in (ROOT / name).rglob("*.py"):
            if ".venv" in path.parts or "node_modules" in path.parts:
                continue
            for stmt in _statement_texts(path.read_text(encoding="utf-8")):
                checked += 1
                head = stmt.split(" WHERE ", 1)[0]
                if not BUMP_RE.search(head):
                    offenders.append(f"{path.relative_to(ROOT)}: {head[:80]}")
    assert checked >= 5, "scan found too few statements; the pattern is broken"
    assert offenders == []


def test_scan_detects_a_missing_bump() -> None:
    bad = '"UPDATE platform.mission SET x = 1 "\n"WHERE mission_id = :m"'
    assert not BUMP_RE.search(_statement_texts(bad)[0].split(" WHERE ", 1)[0])


class _Result:
    def __init__(self, value: Any = 0) -> None:
        self.rowcount = 1
        self._value = value

    def scalar_one(self) -> Any:
        return self._value


class _Session:
    def __init__(self, scalar: Any = 1) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._scalar = scalar

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        self.calls.append((str(statement), dict(params or {})))
        return _Result(self._scalar)


class _Tx(SqlReconcileTx):
    def load_mission(self, mission_id: Any) -> Any:
        class _M:
            state = MissionState.SUCCEEDED

        return _M()

    def append_event(self, *args: Any, **kwargs: Any) -> None:
        return None

    def record_audit(self, *args: Any, **kwargs: Any) -> None:
        return None


def test_record_terminal_hook_failure_bumps_version() -> None:
    session = _Session(scalar=1)
    tx = _Tx(session, uuid4(), "cloud")  # type: ignore[arg-type]
    tx.record_terminal_hook_failure(uuid4(), "hook", None)  # type: ignore[arg-type]
    sql = session.calls[0][0]
    assert "terminal_hook_failures = terminal_hook_failures + 1" in sql
    assert "version = version + 1" in sql and "updated_at = now()" in sql


def test_reset_terminal_hook_failures_bumps_version() -> None:
    session = _Session()
    SqlReconcileTx(session, uuid4(), "cloud").reset_terminal_hook_failures(uuid4())  # type: ignore[arg-type]
    sql = session.calls[0][0]
    assert "terminal_hook_failures = 0" in sql and "version = version + 1" in sql


def test_mark_cancel_requested_bumps_version() -> None:
    session = _Session()
    SqlCancelTx(session, uuid4(), "cloud").mark_cancel_requested(uuid4())  # type: ignore[arg-type]
    sql = session.calls[0][0]
    assert "cancel_requested_at = now()" in sql
    assert "version = version + 1" in sql and "updated_at = now()" in sql
