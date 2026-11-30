"""Statement shape of ``SqlRunnerStore`` with a recording fake session (task 6.3).

No database is used. The fake session records every statement and its bound parameters and
returns scripted rows, so the tests check tenant and app scoping, text-cast UUID binding, version
compare-and-set, lease refusal in housekeeping mode and the task envelope. Database behavior is
covered by tests/integration/test_mission_runner_store_integration.py.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from mission_core.domain.models import MissionState, MissionVersionConflict, StaleLeaseError
from mission_core.domain.plan import Plan, PlanTask
from mission_core.repositories.runner_store import SqlRunnerStore
from mission_core.services.runner_ports import MissionView

TENANT = uuid4()
APP = "cloud"
MISSION = uuid4()
NOW = datetime(2030, 1, 1, tzinfo=UTC)


class Result:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None, rowcount: int = 1) -> None:
        self.rows = rows or []
        self.rowcount = rowcount

    def first(self) -> tuple[Any, ...] | None:
        return self.rows[0] if self.rows else None

    def all(self) -> list[tuple[Any, ...]]:
        return list(self.rows)

    def one(self) -> tuple[Any, ...]:
        return self.rows[0]

    def scalar_one(self) -> Any:
        return self.rows[0][0]


class RecordingSession:
    def __init__(self, script: list[tuple[str, Result]] | None = None) -> None:
        self.script = script or []
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Result:
        sql = str(statement)
        self.calls.append((sql, dict(params or {})))
        for key, result in self.script:
            if key in sql:
                return result
        if "COALESCE(MAX(sequence)" in sql:
            return Result([(1,)])
        return Result([(MISSION,)])

    def sql(self) -> list[str]:
        return [sql for sql, _ in self.calls]


def _store(session: RecordingSession, *, leased: bool = True) -> SqlRunnerStore:
    @contextmanager
    def opener() -> Iterator[Any]:
        yield session

    return SqlRunnerStore(opener, TENANT, APP, leased=leased)


def _mission_row(state: str = "running", version: int = 3) -> tuple[Any, ...]:
    return (
        str(MISSION),
        str(TENANT),
        APP,
        "t",
        "obj",
        state,
        "corr",
        "hash",
        NOW + timedelta(hours=1),
        None,
        0,
        version,
    )


def _view(state: MissionState = MissionState.RUNNING, version: int = 3) -> MissionView:
    return MissionView(
        mission_id=MISSION,
        tenant_id=TENANT,
        app_id=APP,
        mission_type="t",
        objective="obj",
        state=state,
        version=version,
        deadline_at=NOW + timedelta(hours=1),
        correlation_id="corr",
    )


def test_load_mission_is_scoped_and_binds_ids_as_text() -> None:
    session = RecordingSession([("FROM platform.mission ", Result([_mission_row()]))])
    view = _store(session).load_mission(MISSION)
    sql, params = session.calls[0]
    assert "tenant_id = CAST(:tenant_id AS uuid)" in sql and "app_id = :app_id" in sql
    assert params == {"tenant_id": str(TENANT), "app_id": APP, "mission_id": str(MISSION)}
    assert view.state is MissionState.RUNNING and view.version == 3


def test_missing_mission_raises_lookup_error() -> None:
    session = RecordingSession([("FROM platform.mission ", Result([]))])
    with pytest.raises(LookupError):
        _store(session).load_mission(MISSION)


def test_save_transition_is_version_conditional_and_writes_event_and_audit() -> None:
    session = RecordingSession()
    saved = _store(session).save_transition(_view(), MissionState.VERIFYING, "none", "M7")
    update_sql, params = session.calls[0]
    assert update_sql.startswith("UPDATE platform.mission SET state")
    assert "version = :version" in update_sql and "state = :from_state" in update_sql
    assert params["version"] == 3 and params["from_state"] == "running"
    assert any("INSERT INTO platform.mission_event" in sql for sql in session.sql())
    assert any("INSERT INTO platform.audit_event" in sql for sql in session.sql())
    assert saved.state is MissionState.VERIFYING and saved.version == 4


def test_save_transition_conflict_writes_no_event() -> None:
    session = RecordingSession([("UPDATE platform.mission SET state", Result(rowcount=0))])
    with pytest.raises(MissionVersionConflict):
        _store(session).save_transition(_view(), MissionState.VERIFYING, "none", "M7")
    assert len(session.calls) == 1


def test_start_task_increments_attempt_count_in_one_statement() -> None:
    session = RecordingSession([("UPDATE platform.mission_task", Result([(2,)]))])
    assert _store(session).start_task(uuid4()) == 2
    sql = session.calls[0][0]
    assert "attempt_count = attempt_count + 1" in sql and "status = 'pending'" in sql
    assert "RETURNING attempt_count" in sql and "tenant_id = CAST(:tenant_id AS uuid)" in sql


def test_start_task_refuses_a_task_that_is_not_pending() -> None:
    session = RecordingSession([("UPDATE platform.mission_task", Result([]))])
    with pytest.raises(MissionVersionConflict):
        _store(session).start_task(uuid4())


def test_set_task_status_rejects_unknown_status_before_any_statement() -> None:
    session = RecordingSession()
    with pytest.raises(ValueError):
        _store(session).set_task_status(uuid4(), "done")
    assert session.calls == []


def test_accept_plan_stores_envelope_order_and_dependencies() -> None:
    plan = Plan(
        tasks=[
            PlanTask(name="b", tool_name="t", input={"q": "1"}),
            PlanTask(name="a", tool_name="t", depends_on=["b"]),
        ]
    )
    ids = {"a": str(uuid4()), "b": str(uuid4())}
    session = RecordingSession(
        [
            ("FROM platform.mission ", Result([_mission_row("planning")])),
            ("SELECT CAST(task_id AS text), name", Result([(i, n) for n, i in ids.items()])),
        ]
    )
    _store(session).accept_plan(MISSION, plan, {"a": True, "b": False})
    inserts = [c for c in session.calls if "INSERT INTO platform.mission_task " in c[0]]
    assert [c[1]["name"] for c in inserts] == ["b", "a"]
    assert all("ON CONFLICT (mission_id, name) DO NOTHING" in c[0] for c in inserts)
    assert json.loads(inserts[0][1]["input_ref"]) == {"v": 1, "seq": 0, "input": {"q": "1"}}
    assert inserts[1][1]["safe"] is True
    deps = [c for c in session.calls if "mission_task_dependency" in c[0] and "INSERT" in c[0]]
    assert len(deps) == 1
    assert deps[0][1]["task_id"] == ids["a"] and deps[0][1]["parent_id"] == ids["b"]


def test_load_tasks_orders_by_plan_position_and_resolves_dependencies() -> None:
    first, second = uuid4(), uuid4()
    envelope_1 = json.dumps({"v": 1, "seq": 1, "input": {"q": "x"}})
    envelope_0 = json.dumps({"v": 1, "seq": 0, "input": {}})
    session = RecordingSession(
        [
            (
                "input_ref, attempt_count",
                Result(
                    [
                        (str(first), "a", "pending", "t", "1", envelope_1, 0, True),
                        (str(second), "b", "succeeded", "t", "1", envelope_0, 1, False),
                    ]
                ),
            ),
            ("mission_task_dependency", Result([(str(first), "b")])),
        ]
    )
    tasks = _store(session).load_tasks(MISSION)
    assert [t.name for t in tasks] == ["b", "a"]
    assert tasks[1].depends_on == ("b",) and tasks[1].input == {"q": "x"}
    assert tasks[0].attempt_count == 1


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        (None, "none"),
        ("intended", "intended"),
        ("receipted", "receipted"),
        ("confirmed_applied", "receipted"),
        ("confirmed_not_applied", "none"),
        ("unresolved", "unresolved"),
    ],
)
def test_intent_state_mapping(stored: str | None, expected: str) -> None:
    rows = [] if stored is None else [(stored,)]
    session = RecordingSession([("FROM platform.action_intent", Result(rows))])
    assert _store(session).intent_state(uuid4()) == expected


def test_housekeeping_store_refuses_a_mission_with_a_live_lease() -> None:
    session = RecordingSession()  # the lease probe returns a row, so the lease is live
    with pytest.raises(StaleLeaseError):
        _store(session, leased=False).save_transition(
            _view(), MissionState.FAILED, "deadline_exceeded", "M8"
        )
    assert len(session.calls) == 1 and "lease_expires_at > now()" in session.calls[0][0]


def test_housekeeping_store_writes_when_unleased() -> None:
    session = RecordingSession([("lease_expires_at > now()", Result([]))])
    saved = _store(session, leased=False).save_transition(
        _view(), MissionState.FAILED, "deadline_exceeded", "M8"
    )
    assert saved.state is MissionState.FAILED


@pytest.mark.parametrize("method", ["start_task", "set_task_status", "cancel_pending_tasks"])
def test_housekeeping_store_rejects_worker_only_methods(method: str) -> None:
    session = RecordingSession()
    store = _store(session, leased=False)
    with pytest.raises(RuntimeError):
        if method == "start_task":
            store.start_task(uuid4())
        elif method == "set_task_status":
            store.set_task_status(uuid4(), "failed")
        else:
            store.cancel_pending_tasks(MISSION)
    assert session.calls == []


def test_every_store_statement_is_tenant_and_app_scoped() -> None:
    session = RecordingSession(
        [
            ("FROM platform.mission ", Result([_mission_row()])),
            ("UPDATE platform.mission_task", Result([(1,)])),
            ("input_ref, attempt_count", Result([])),
            ("mission_task_dependency", Result([])),
            ("SUM(", Result([(0,)])),
            ("count(*)", Result([(0,)])),
        ]
    )
    store = _store(session)
    store.load_mission(MISSION)
    store.load_tasks(MISSION)
    store.tokens_used(MISSION)
    store.unresolved_intents(MISSION)
    store.intent_state(uuid4())
    store.start_task(uuid4())
    store.cancel_pending_tasks(MISSION)
    own = [
        sql
        for sql in session.sql()
        if "COALESCE(MAX(sequence)" not in sql and "FOR UPDATE" not in sql
    ]
    assert own and all("tenant_id" in sql and "app_id" in sql for sql in own)
