"""SQL implementation of ``CreateTx``: one scoped transaction per mission creation (R1, R2).

The caller opens the transaction with ``scoped_transaction`` (tenant and app set with
``set_config(..., true)`` first, pooler compatible, nothing session-level). Tenant and app are in
every WHERE clause as well, so isolation does not rest on RLS alone. UUIDs are bound as text and
cast in SQL, so a transaction pooler needs no parameter type inference.

Replays are detected race-safely: the mission insert uses ``ON CONFLICT (tenant_id, app_id,
idempotency_key) DO NOTHING``. A concurrent creator blocks on the unique index until the first
transaction ends, then inserts nothing, and the caller re-reads the winner. The conflict target
is the column list, not the constraint name.
"""

# ruff: noqa: S608
# Only module constants (_SCOPE, _MISSION_COLUMNS) are joined into statements. Every value is bound.
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from uuid import UUID, uuid4

from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.domain.models import MissionState
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    AuditEventStore,
    MissionEventStore,
    RequiredRuleRepository,
)
from mission_core.services.create_ports import (
    CreateActor,
    CreateCommand,
    NewTask,
    StoredMission,
)
from mission_core.services.verification_engine import RuleSpec

_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
_MISSION_COLUMNS = (
    "mission_id, mission_type, app_id, state, version, request_hash, correlation_id, "
    "created_at, deadline_at"
)
_TERMINAL = "('succeeded', 'failed', 'cancelled')"


def _stored(r: Sequence[Any]) -> StoredMission:
    return StoredMission(
        mission_id=r[0],
        mission_type=str(r[1]),
        app_id=str(r[2]),
        state=MissionState(str(r[3])),
        version=int(r[4]),
        request_hash=str(r[5]),
        correlation_id=str(r[6]),
        created_at=r[7],
        deadline_at=r[8],
    )


class SqlCreateTx:
    def __init__(
        self, session: Session, tenant_id: UUID, app_id: str, redactor: Redactor | None = None
    ) -> None:
        self._session = session
        self.tenant_id = tenant_id
        self.app_id = app_id
        self._redactor = redactor or Redactor()

    def _scope(self) -> dict[str, object]:
        return {"tenant_id": str(self.tenant_id), "app_id": self.app_id}

    def membership_role(self, issuer: str, subject: str) -> str | None:
        row = self._session.execute(
            text(
                "SELECT role FROM platform.memberships_for_subject(:issuer, :subject) "
                "WHERE tenant_id = CAST(:tenant_id AS uuid)"
            ),
            {"issuer": issuer, "subject": subject, "tenant_id": str(self.tenant_id)},
        ).first()
        return None if row is None else str(row[0])

    def find_by_key(self, idempotency_key: str) -> StoredMission | None:
        row = self._session.execute(
            text(
                f"SELECT {_MISSION_COLUMNS} FROM platform.mission "
                f"WHERE {_SCOPE} AND idempotency_key = :key"
            ),
            {**self._scope(), "key": idempotency_key},
        ).first()
        return None if row is None else _stored(row)

    def lock_and_count_active(self) -> int:
        # Transaction-level advisory lock: released at COMMIT or ROLLBACK, pooler compatible.
        self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:scope_key, 0))"),
            {"scope_key": f"mission-create:{self.tenant_id}:{self.app_id}"},
        )
        count = self._session.execute(
            text(
                f"SELECT count(*) FROM platform.mission WHERE {_SCOPE} AND state NOT IN {_TERMINAL}"
            ),
            self._scope(),
        ).scalar_one()
        return int(count)

    def insert_mission(
        self, cmd: CreateCommand, actor: CreateActor, correlation_id: str
    ) -> StoredMission | None:
        row = self._session.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) "
                "VALUES (CAST(:mission_id AS uuid), CAST(:tenant_id AS uuid), :app_id, "
                ":mission_type, :objective, 'queued', 'none', :actor_issuer, :actor_subject, "
                ":correlation_id, :key, :request_hash, "
                "now() + make_interval(secs => :deadline_seconds)) "
                "ON CONFLICT (tenant_id, app_id, idempotency_key) DO NOTHING "
                f"RETURNING {_MISSION_COLUMNS}"
            ),
            {
                **self._scope(),
                "mission_id": str(cmd.mission_id),
                "mission_type": cmd.mission_type,
                "objective": cmd.objective,
                "actor_issuer": actor.identity.issuer,
                "actor_subject": actor.identity.subject,
                "correlation_id": correlation_id,
                "key": cmd.idempotency_key,
                "request_hash": cmd.request_hash,
                "deadline_seconds": cmd.deadline_seconds,
            },
        ).first()
        return None if row is None else _stored(row)

    def snapshot_rules(self, mission_id: UUID, rules: tuple[RuleSpec, ...]) -> None:
        RequiredRuleRepository(self._session, self.tenant_id, self.app_id).snapshot(
            mission_id, rules
        )

    def insert_tasks(
        self, mission_id: UUID, correlation_id: str, tasks: tuple[NewTask, ...]
    ) -> None:
        ids = {task.name: uuid4() for task in tasks}
        for task in tasks:
            self._session.execute(
                text(
                    "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                    "name, tool_name, tool_version, status, idempotent_safe, correlation_id, "
                    "input_ref) VALUES (CAST(:task_id AS uuid), CAST(:mission_id AS uuid), "
                    "CAST(:tenant_id AS uuid), :app_id, :name, :tool_name, :tool_version, "
                    "'pending', :idempotent_safe, :correlation_id, :input_ref)"
                ),
                {
                    **self._scope(),
                    "task_id": str(ids[task.name]),
                    "mission_id": str(mission_id),
                    "name": task.name,
                    "tool_name": task.tool_name,
                    "tool_version": task.tool_version,
                    "idempotent_safe": task.idempotent_safe,
                    "correlation_id": correlation_id,
                    "input_ref": task.input_ref,
                },
            )
        for task in tasks:
            for dependency in task.depends_on:
                self._session.execute(
                    text(
                        "INSERT INTO platform.mission_task_dependency (tenant_id, app_id, "
                        "mission_id, task_id, depends_on_task_id) VALUES "
                        "(CAST(:tenant_id AS uuid), :app_id, CAST(:mission_id AS uuid), "
                        "CAST(:task_id AS uuid), CAST(:depends_on AS uuid))"
                    ),
                    {
                        **self._scope(),
                        "mission_id": str(mission_id),
                        "task_id": str(ids[task.name]),
                        "depends_on": str(ids[dependency]),
                    },
                )

    def insert_idempotency(self, cmd: CreateCommand) -> None:
        self._session.execute(
            text(
                "INSERT INTO platform.mission_idempotency (tenant_id, app_id, idempotency_key, "
                "request_hash, mission_id) VALUES (CAST(:tenant_id AS uuid), :app_id, :key, "
                ":request_hash, CAST(:mission_id AS uuid))"
            ),
            {
                **self._scope(),
                "key": cmd.idempotency_key,
                "request_hash": cmd.request_hash,
                "mission_id": str(cmd.mission_id),
            },
        )

    def insert_dispatch(self, mission_id: UUID) -> None:
        self._session.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id) VALUES (CAST(:dispatch_id AS uuid), CAST(:mission_id AS uuid), "
                "CAST(:tenant_id AS uuid), :app_id)"
            ),
            {**self._scope(), "dispatch_id": str(uuid4()), "mission_id": str(mission_id)},
        )

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: CreateActor
    ) -> None:
        MissionEventStore(self._session, self.tenant_id, self.app_id).append(
            mission_id,
            event_type,
            payload,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            "user",
            self._redactor,
        )

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: CreateActor,
    ) -> None:
        AuditEventStore(self._session, self.tenant_id, self.app_id).record(
            self.tenant_id,
            self.app_id,
            mission_id,
            action,
            target_id,
            actor.correlation_id,
            ActorIdentity(actor.identity.issuer, actor.identity.subject),
            "user",
            payload,
            self._redactor,
        )


def create_tx_opener(
    engine: Engine,
    tenant_id: UUID,
    app_id: str,
    *,
    redactor: Redactor | None = None,
) -> Callable[[], AbstractContextManager[SqlCreateTx]]:
    """Opener for ``MissionService.create``: one scoped transaction per call."""

    @contextmanager
    def opener() -> Iterator[SqlCreateTx]:
        with scoped_transaction(engine, tenant_id, app_id) as session:
            yield SqlCreateTx(session, tenant_id, app_id, redactor)

    return opener
