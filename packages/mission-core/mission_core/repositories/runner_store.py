"""SQL ``RunnerStore`` for ``WorkerRunner`` (task 6.3).

Every method is one atomic step in its own scoped transaction. Tenant and app are set with
``set_config(..., true)`` first (pooler compatible, nothing session-level) and appear in every
WHERE clause as well, so isolation does not rest on RLS alone.

Two modes:

* **Leased** (``leased_runner_store``): each transaction goes through ``FencedTx``. It locks the
  claimed dispatch row ``FOR SHARE`` on open and rechecks the lease epoch and owner
  immediately before commit, so a reclaimed worker raises ``StaleLeaseError`` and writes nothing.
* **Housekeeping** (``housekeeping_runner_store``): used by the poller for missions whose lease
  expired or never existed. It has no lease. Each write is guarded by a check that no live lease
  exists, and by the mission version compare-and-set. Only the housekeeping methods are allowed.

UUIDs are bound as text and cast in SQL (``CAST(:x AS uuid)``), so a transaction pooler needs no
parameter type inference.

Storage notes (no schema change was made for this task):

* ``mission_task`` has no input or position column. The task input and the plan position are kept
  as a JSON envelope in ``input_ref`` (``{"v": 1, "seq": n, "input": {...}}``). Tool input is
  validated against the tool schema before it is stored and is read back only through that
  envelope.
* Dependencies are rows of ``mission_task_dependency``.
"""

# ruff: noqa: S608
# Only module constants (_SCOPE, _MISSION_COLUMNS) are joined into statements. Every value is bound.
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agent_runtime.schemas.request_result import AgentResult
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState, MissionVersionConflict, StaleLeaseError
from mission_core.domain.plan import Plan
from mission_core.repositories.approval_tx import SqlApprovalTx
from mission_core.repositories.dispatch import DispatchRepository
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    AgentRunEnd,
    AgentRunRecorder,
    AuditAction,
    AuditEventStore,
    MissionEventStore,
)
from mission_core.services.approval_service import ApprovalActor
from mission_core.services.fenced_tx import FencedTx, LeaseDispatch
from mission_core.services.runner_ports import (
    TERMINAL_STATES,
    HousekeepingItem,
    IntentState,
    MissionView,
    TaskRow,
)

SYSTEM_ISSUER = "zogo-system"
DEFAULT_ACTOR_SUBJECT = "mission-worker"
_ENVELOPE_VERSION = 1
_TASK_STATUSES = frozenset(
    {
        "pending",
        "running",
        "awaiting_approval",
        "succeeded",
        "failed",
        "skipped",
        "cancelled",
        "needs_attention",
    }
)

SessionHook = Callable[[Session], None]
TxOpener = Callable[[], AbstractContextManager[Session]]

_MISSION_COLUMNS = (
    "CAST(mission_id AS text), CAST(tenant_id AS text), app_id, mission_type, objective, "
    "state, correlation_id, request_hash, deadline_at, cancel_requested_at, "
    "terminal_hook_failures, version"
)
_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
_UNLEASED_CHECK = text(
    "SELECT 1 FROM platform.mission_dispatch "
    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
    "AND lease_expires_at IS NOT NULL AND lease_expires_at > now() FOR KEY SHARE"
)


def _view(row: Any) -> MissionView:
    return MissionView(
        mission_id=UUID(str(row[0])),
        tenant_id=UUID(str(row[1])),
        app_id=str(row[2]),
        mission_type=str(row[3]),
        objective=str(row[4]),
        state=MissionState(str(row[5])),
        correlation_id=str(row[6]),
        request_hash=str(row[7]),
        deadline_at=row[8],
        cancel_requested_at=row[9],
        terminal_hook_failures=int(row[10]),
        version=int(row[11]),
    )


def _envelope(seq: int, payload: dict[str, object]) -> str:
    return json.dumps(
        {"v": _ENVELOPE_VERSION, "seq": seq, "input": payload},
        separators=(",", ":"),
        sort_keys=True,
    )


def read_retry(value: object) -> int:
    """Reconciliation count kept in the ``input_ref`` envelope (``{"retry": n}``), 0 if absent."""

    if not isinstance(value, str) or not value:
        return 0
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return 0
    retry = data.get("retry") if isinstance(data, dict) else None
    return retry if isinstance(retry, int) and not isinstance(retry, bool) and retry > 0 else 0


def _read_envelope(value: object) -> tuple[int, dict[str, object]]:
    if not isinstance(value, str) or not value:
        return 0, {}
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return 0, {}
    if not isinstance(data, dict) or data.get("v") != _ENVELOPE_VERSION:
        return 0, {}
    raw_input = data.get("input")
    seq = data.get("seq")
    return (
        seq if isinstance(seq, int) else 0,
        dict(raw_input) if isinstance(raw_input, dict) else {},
    )


class SqlRunnerStore:
    """``RunnerStore`` over scoped (and, when leased, lease-fenced) transactions."""

    def __init__(
        self,
        opener: TxOpener,
        tenant_id: UUID,
        app_id: str,
        *,
        leased: bool,
        redactor: Redactor | None = None,
        actor_subject: str = DEFAULT_ACTOR_SUBJECT,
    ) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._leased = leased
        self._redactor = redactor or Redactor()
        self._actor = ActorIdentity(SYSTEM_ISSUER, actor_subject)

    # ------------------------------------------------------------------ plumbing

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": str(self._tenant_id), "app_id": self._app_id}

    def _require_leased(self) -> None:
        if not self._leased:
            raise RuntimeError("this RunnerStore has no lease; the method needs a claimed dispatch")

    @contextmanager
    def _tx(self, unleased_mission: UUID | None = None) -> Iterator[Session]:
        """Open one transaction. In housekeeping mode, refuse a mission with a live lease."""
        with self._opener() as session:
            if not self._leased and unleased_mission is not None:
                live = session.execute(
                    _UNLEASED_CHECK, {**self._scope(), "mission_id": str(unleased_mission)}
                ).first()
                if live is not None:
                    raise StaleLeaseError("mission has a live lease")
            yield session

    def _mission_row(self, session: Session, mission_id: UUID, lock: bool = False) -> MissionView:
        row = session.execute(
            text(
                f"SELECT {_MISSION_COLUMNS} FROM platform.mission "  # noqa: S608 (constants)
                "WHERE mission_id = CAST(:mission_id AS uuid) AND "
                + _SCOPE
                + (" FOR UPDATE" if lock else "")
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).first()
        if row is None:
            raise LookupError("mission not found in this tenant and app")
        return _view(row)

    def _append_event(
        self,
        session: Session,
        mission_id: UUID,
        event_type: str,
        payload: dict[str, object],
        correlation_id: str,
    ) -> None:
        MissionEventStore(session, self._tenant_id, self._app_id).append(
            mission_id,
            event_type,
            payload,
            correlation_id,
            self._actor,
            "system",
            self._redactor,
        )

    def _audit(
        self,
        session: Session,
        mission_id: UUID,
        action: AuditAction,
        target_id: str,
        correlation_id: str,
        payload: dict[str, object],
    ) -> None:
        AuditEventStore(session, self._tenant_id, self._app_id).record(
            self._tenant_id,
            self._app_id,
            mission_id,
            action.value,
            target_id,
            correlation_id,
            self._actor,
            "system",
            payload,
            self._redactor,
        )

    def _task_mission(self, session: Session, task_id: UUID) -> tuple[UUID, str]:
        row = session.execute(
            text(
                "SELECT CAST(mission_id AS text), correlation_id FROM platform.mission_task "
                "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE
            ),
            {**self._scope(), "task_id": str(task_id)},
        ).first()
        if row is None:
            raise LookupError("task not found in this tenant and app")
        return UUID(str(row[0])), str(row[1])

    # ------------------------------------------------------------------ reads

    def load_mission(self, mission_id: UUID) -> MissionView:
        with self._tx() as session:
            return self._mission_row(session, mission_id)

    def load_tasks(self, mission_id: UUID) -> list[TaskRow]:
        with self._tx() as session:
            params = {**self._scope(), "mission_id": str(mission_id)}
            rows = session.execute(
                text(
                    "SELECT CAST(task_id AS text), name, status, tool_name, tool_version, "
                    "input_ref, attempt_count, idempotent_safe FROM platform.mission_task "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
                ),
                params,
            ).all()
            dep_rows = session.execute(
                text(
                    "SELECT CAST(d.task_id AS text), p.name "
                    "FROM platform.mission_task_dependency d "
                    "JOIN platform.mission_task p ON p.task_id = d.depends_on_task_id "
                    "AND p.tenant_id = d.tenant_id AND p.app_id = d.app_id "
                    "WHERE d.mission_id = CAST(:mission_id AS uuid) "
                    "AND d.tenant_id = CAST(:tenant_id AS uuid) AND d.app_id = :app_id"
                ),
                params,
            ).all()
        depends: dict[str, list[str]] = {}
        for task_key, parent_name in dep_rows:
            depends.setdefault(str(task_key), []).append(str(parent_name))
        ordered: list[tuple[int, str, TaskRow]] = []
        for row in rows:
            seq, task_input = _read_envelope(row[5])
            task = TaskRow(
                task_id=UUID(str(row[0])),
                name=str(row[1]),
                status=str(row[2]),
                tool_name=str(row[3]),
                tool_version=str(row[4]),
                input=task_input,
                depends_on=tuple(sorted(depends.get(str(row[0]), []))),
                attempt_count=int(row[6]),
                idempotent_safe=bool(row[7]),
                retry=read_retry(row[5]),
            )
            ordered.append((seq, task.name, task))
        ordered.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in ordered]

    def tokens_used(self, mission_id: UUID) -> int:
        with self._tx() as session:
            value = session.execute(
                text(
                    "SELECT COALESCE(SUM(COALESCE(tokens_in, 0) + COALESCE(tokens_out, 0)), 0) "
                    "FROM platform.agent_run WHERE mission_id = CAST(:mission_id AS uuid) AND "
                    + _SCOPE
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).scalar_one()
        return int(value)

    def unresolved_intents(self, mission_id: UUID) -> int:
        with self._tx() as session:
            return self._count_open_intents(session, mission_id)

    def _count_open_intents(self, session: Session, mission_id: UUID) -> int:
        value = session.execute(
            text(
                "SELECT count(*) FROM platform.action_intent "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                "AND status IN ('intended', 'unresolved')"
            ),
            {**self._scope(), "mission_id": str(mission_id)},
        ).scalar_one()
        return int(value)

    def intent_state(self, task_id: UUID) -> IntentState:
        """Latest intent of the task.

        ``confirmed_applied`` maps to ``receipted`` so the runner resumes at the postcondition
        read and never runs the write again. ``confirmed_not_applied`` maps to ``none``.
        """

        with self._tx() as session:
            row = session.execute(
                text(
                    "SELECT status FROM platform.action_intent "
                    "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE + " "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {**self._scope(), "task_id": str(task_id)},
            ).first()
        if row is None:
            return "none"
        status = str(row[0])
        if status == "intended":
            return "intended"
        if status == "unresolved":
            return "unresolved"
        if status in {"receipted", "confirmed_applied"}:
            return "receipted"
        return "none"

    # ------------------------------------------------------------------ writes

    def mark_intent_unresolved(self, task_id: UUID) -> None:
        self._require_leased()
        with self._tx() as session:
            mission_id, correlation_id = self._task_mission(session, task_id)
            result = session.execute(
                text(
                    "UPDATE platform.action_intent SET status = 'unresolved', updated_at = now() "
                    "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE + " "
                    "AND status = 'intended' RETURNING CAST(intent_id AS text)"
                ),
                {**self._scope(), "task_id": str(task_id)},
            )
            changed = result.all()
            for row in changed:
                self._append_event(
                    session,
                    mission_id,
                    "action_unresolved",
                    {"intent_id": str(row[0]), "reason": "lease_lost_before_receipt"},
                    correlation_id,
                )
                self._audit(
                    session,
                    mission_id,
                    AuditAction.ACTION_UNRESOLVED,
                    str(row[0]),
                    correlation_id,
                    {"task_id": str(task_id)},
                )

    def save_transition(
        self,
        mission: MissionView,
        to_state: MissionState,
        reason: str,
        transition_id: str,
    ) -> MissionView:
        """State, event and audit in one transaction, conditional on the mission version."""

        with self._tx(unleased_mission=mission.mission_id) as session:
            result = session.execute(
                text(
                    "UPDATE platform.mission SET state = :state, state_reason = :reason, "
                    "version = version + 1, updated_at = now() "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                    "AND version = :version AND state = :from_state"
                ),
                {
                    **self._scope(),
                    "mission_id": str(mission.mission_id),
                    "state": to_state.value,
                    "reason": reason,
                    "version": mission.version,
                    "from_state": mission.state.value,
                },
            )
            if int(getattr(result, "rowcount", 0)) != 1:
                raise MissionVersionConflict("mission version or state changed")
            payload: dict[str, object] = {
                "from": mission.state.value,
                "to": to_state.value,
                "reason": reason,
                "transition": transition_id,
                "version": mission.version + 1,
            }
            self._append_event(
                session, mission.mission_id, "state_transition", payload, mission.correlation_id
            )
            self._audit(
                session,
                mission.mission_id,
                AuditAction.STATE_TRANSITION,
                str(mission.mission_id),
                mission.correlation_id,
                payload,
            )
        return replace(mission, state=to_state, version=mission.version + 1)

    def accept_plan(self, mission_id: UUID, plan: Plan, idempotent_safe: dict[str, bool]) -> None:
        """Persist tasks and dependencies. Repeating the call adds nothing."""

        self._require_leased()
        with self._tx() as session:
            mission = self._mission_row(session, mission_id, lock=True)
            for seq, task in enumerate(plan.tasks):
                session.execute(
                    text(
                        "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, "
                        "app_id, name, tool_name, tool_version, status, attempt_count, "
                        "idempotent_safe, correlation_id, input_ref) VALUES "
                        "(CAST(:task_id AS uuid), CAST(:mission_id AS uuid), "
                        "CAST(:tenant_id AS uuid), :app_id, :name, :tool_name, :tool_version, "
                        "'pending', 0, :safe, :correlation_id, :input_ref) "
                        "ON CONFLICT (mission_id, name) DO NOTHING"
                    ),
                    {
                        **self._scope(),
                        "task_id": str(uuid4()),
                        "mission_id": str(mission_id),
                        "name": task.name,
                        "tool_name": task.tool_name,
                        "tool_version": task.tool_version,
                        "safe": bool(idempotent_safe.get(task.name, False)),
                        "correlation_id": mission.correlation_id,
                        "input_ref": _envelope(seq, dict(task.input)),
                    },
                )
            ids = {
                str(row[1]): str(row[0])
                for row in session.execute(
                    text(
                        "SELECT CAST(task_id AS text), name FROM platform.mission_task "
                        "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
                    ),
                    {**self._scope(), "mission_id": str(mission_id)},
                ).all()
            }
            for task in plan.tasks:
                for parent in task.depends_on:
                    session.execute(
                        text(
                            "INSERT INTO platform.mission_task_dependency (tenant_id, app_id, "
                            "mission_id, task_id, depends_on_task_id) VALUES "
                            "(CAST(:tenant_id AS uuid), :app_id, CAST(:mission_id AS uuid), "
                            "CAST(:task_id AS uuid), CAST(:parent_id AS uuid)) "
                            "ON CONFLICT (task_id, depends_on_task_id) DO NOTHING"
                        ),
                        {
                            **self._scope(),
                            "mission_id": str(mission_id),
                            "task_id": ids[task.name],
                            "parent_id": ids[parent],
                        },
                    )
            self._append_event(
                session,
                mission_id,
                "plan_accepted",
                {"task_count": len(plan.tasks)},
                mission.correlation_id,
            )

    def record_event(self, mission_id: UUID, event_type: str, payload: dict[str, object]) -> None:
        with self._tx(unleased_mission=mission_id) as session:
            mission = self._mission_row(session, mission_id)
            self._append_event(session, mission_id, event_type, payload, mission.correlation_id)

    def record_agent_run(self, mission_id: UUID, agent_name: str, result: AgentResult) -> None:
        self._require_leased()
        with self._tx() as session:
            mission = self._mission_row(session, mission_id)
            recorder = AgentRunRecorder(session, self._tenant_id, self._app_id)
            recorder.insert(
                result.run_id,
                mission_id,
                agent_name,
                agent_name,
                None,
                model_profile=result.model_profile_used,
                correlation_id=mission.correlation_id,
            )
            code = None
            if result.error is not None:
                code = str(getattr(result.error.code, "value", result.error.code))
            recorder.end(
                result.run_id,
                AgentRunEnd(
                    ended=True,
                    outcome=result.outcome,
                    tokens_in=result.usage.tokens_in,
                    tokens_out=result.usage.tokens_out,
                    usage=result.usage.model_dump(),
                    error_code=code,
                ),
            )

    def start_task(self, task_id: UUID) -> int:
        """``pending`` to ``running`` and ``attempt_count + 1`` in one statement.

        The partial unique index ``mission_task_one_running`` makes a second running task an
        integrity error, so one task at a time holds in the database too.
        """

        self._require_leased()
        with self._tx() as session:
            row = session.execute(
                text(
                    "UPDATE platform.mission_task SET status = 'running', "
                    "attempt_count = attempt_count + 1 "
                    "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE + " "
                    "AND status = 'pending' RETURNING attempt_count"
                ),
                {**self._scope(), "task_id": str(task_id)},
            ).first()
        if row is None:
            raise MissionVersionConflict("task is not pending")
        return int(row[0])

    def set_task_status(self, task_id: UUID, status: str, output_ref: str | None = None) -> None:
        if status not in _TASK_STATUSES:
            raise ValueError("unknown task status")
        self._require_leased()
        with self._tx() as session:
            result = session.execute(
                text(
                    "UPDATE platform.mission_task SET status = :status, "
                    "output_ref = COALESCE(:output_ref, output_ref) "
                    "WHERE task_id = CAST(:task_id AS uuid) AND " + _SCOPE
                ),
                {
                    **self._scope(),
                    "task_id": str(task_id),
                    "status": status,
                    "output_ref": output_ref,
                },
            )
            if int(getattr(result, "rowcount", 0)) != 1:
                raise LookupError("task not found in this tenant and app")

    def cancel_pending_tasks(self, mission_id: UUID) -> int:
        self._require_leased()
        with self._tx() as session:
            result = session.execute(
                text(
                    "UPDATE platform.mission_task SET status = 'cancelled' "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE + " "
                    "AND status IN ('pending', 'awaiting_approval')"
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            )
        return int(getattr(result, "rowcount", 0))

    def expire_pending_approvals(self, mission_id: UUID) -> int:
        """Expire the mission's due approvals and fail their tasks.

        The mission state is left to the runner (M6), so this uses the ``SqlApprovalTx``
        primitives and not ``ApprovalService.expire_due``, which would apply M6 itself.
        """

        with self._tx(unleased_mission=mission_id) as session:
            mission = self._mission_row(session, mission_id, lock=True)
            rows = session.execute(
                text(
                    "SELECT CAST(approval_id AS text), CAST(task_id AS text), expires_at "
                    "FROM platform.approval WHERE mission_id = CAST(:mission_id AS uuid) AND "
                    + _SCOPE
                    + " AND status = 'pending' AND expires_at <= now() "
                    "ORDER BY expires_at FOR UPDATE"
                ),
                {**self._scope(), "mission_id": str(mission_id)},
            ).all()
            tx = SqlApprovalTx(session, self._tenant_id, self._app_id, self._redactor)
            actor = ApprovalActor(
                IdentityKey(self._actor.issuer, self._actor.subject),
                "system",
                "system",
                mission.correlation_id,
            )
            now = datetime.now(UTC)
            expired = 0
            for approval_id, task_id, expires_at in rows:
                approval = UUID(str(approval_id))
                if not tx.mark_decided(approval, "expired", None, None, now):
                    continue
                expired += 1
                tx.append_event(
                    mission_id, "approval_expired", {"approval_id": str(approval)}, actor
                )
                tx.record_audit(
                    mission_id,
                    "approval_expired",
                    str(approval),
                    {"expires_at": expires_at.isoformat()},
                    actor,
                )
                if task_id is not None:
                    tx.set_task_status(UUID(str(task_id)), "failed")
        return expired

    def due_for_housekeeping(self, limit: int = 100) -> list[HousekeepingItem]:
        """Unleased, non-final missions of this tenant and app, with intent and approval facts."""

        items: list[HousekeepingItem] = []
        with self._tx() as session:
            claims = DispatchRepository(session).due_missions(limit)
            for claim in claims:
                row = session.execute(
                    text(
                        f"SELECT {_MISSION_COLUMNS}, "  # noqa: S608 (constants)
                        "(SELECT count(*) FROM platform.action_intent i "
                        "WHERE i.mission_id = m.mission_id AND i.tenant_id = m.tenant_id "
                        "AND i.app_id = m.app_id AND i.status IN ('intended', 'unresolved')), "
                        "EXISTS (SELECT 1 FROM platform.approval a "
                        "WHERE a.mission_id = m.mission_id AND a.tenant_id = m.tenant_id "
                        "AND a.app_id = m.app_id AND a.status = 'pending' "
                        "AND a.expires_at <= now()) "
                        "FROM platform.mission m "
                        "WHERE m.mission_id = CAST(:mission_id AS uuid) "
                        "AND m.tenant_id = CAST(:tenant_id AS uuid) AND m.app_id = :app_id "
                        "AND m.state NOT IN ('succeeded', 'failed', 'cancelled', 'needs_attention')"
                    ),
                    {**self._scope(), "mission_id": claim.mission_id},
                ).first()
                if row is None:
                    continue
                mission = _view(row)
                if mission.state in TERMINAL_STATES:
                    continue
                items.append(
                    HousekeepingItem(
                        mission=mission,
                        unresolved_intents=int(row[12]),
                        approval_expired=bool(row[13]),
                    )
                )
        return items


def leased_runner_store(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    dispatch: LeaseDispatch,
    *,
    redactor: Redactor | None = None,
    session_hook: SessionHook | None = None,
    actor_subject: str = DEFAULT_ACTOR_SUBJECT,
) -> SqlRunnerStore:
    """Store for one claimed Dispatch_Record. Every transaction is lease-fenced."""

    @contextmanager
    def opener() -> Iterator[Session]:
        with FencedTx(engine, tenant_id, app_id, dispatch).begin() as session:
            if session_hook is not None:
                session_hook(session)
            yield session

    return SqlRunnerStore(
        opener,
        tenant_id,
        app_id,
        leased=True,
        redactor=redactor,
        actor_subject=actor_subject,
    )


def housekeeping_runner_store(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    *,
    redactor: Redactor | None = None,
    session_hook: SessionHook | None = None,
    actor_subject: str = DEFAULT_ACTOR_SUBJECT,
) -> SqlRunnerStore:
    """Store for the poller's housekeeping pass over one tenant and app (no lease)."""

    @contextmanager
    def opener() -> Iterator[Session]:
        with scoped_transaction(engine, tenant_id, app_id) as session:
            if session_hook is not None:
                session_hook(session)
            yield session

    return SqlRunnerStore(
        opener,
        tenant_id,
        app_id,
        leased=False,
        redactor=redactor,
        actor_subject=actor_subject,
    )
