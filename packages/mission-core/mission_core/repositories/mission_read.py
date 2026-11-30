"""SQL implementation of ``MissionReader``: one scoped transaction per read (R20).

``scoped_transaction`` sets tenant and app with ``set_config(..., true)`` first. Tenant and app are
in every WHERE clause as well, so isolation does not rest on RLS alone. A mission that is absent,
or that belongs to another tenant or app, gives the same ``None``.
"""

# ruff: noqa: S608
# Only module constants (_SCOPE) are joined into statements. Every value is bound.
from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from mission_core.services.mission_read_ports import (
    EventView,
    EvidenceView,
    MissionDetail,
    PendingApprovalView,
    TaskView,
)

_SCOPE = "tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"


def _json(value: Any) -> dict[str, object]:
    if isinstance(value, str):
        value = json.loads(value)
    return dict(value) if isinstance(value, dict) else {}


def _params(tenant_id: UUID, app_id: str, mission_id: UUID) -> dict[str, object]:
    return {"tenant_id": str(tenant_id), "app_id": app_id, "mission_id": str(mission_id)}


def _exists(session: Session, params: dict[str, object]) -> bool:
    row = session.execute(
        text(
            "SELECT 1 FROM platform.mission WHERE mission_id = CAST(:mission_id AS uuid) AND "
            + _SCOPE
        ),
        params,
    ).first()
    return row is not None


class SqlMissionReader:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get_mission(self, tenant_id: UUID, app_id: str, mission_id: UUID) -> MissionDetail | None:
        params = _params(tenant_id, app_id, mission_id)
        with scoped_transaction(self._engine, tenant_id, app_id) as session:
            row = session.execute(
                text(
                    "SELECT mission_id, mission_type, app_id, objective, state, state_reason, "
                    "cancel_requested_at IS NOT NULL, correlation_id, created_at, updated_at, "
                    "deadline_at FROM platform.mission "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND " + _SCOPE
                ),
                params,
            ).first()
            if row is None:
                return None
            tasks = self._tasks(session, params)
            approvals = self._pending_approvals(session, params)
        return MissionDetail(
            mission_id=row[0],
            mission_type=str(row[1]),
            app_id=str(row[2]),
            objective=str(row[3]),
            state=str(row[4]),
            state_reason=str(row[5]),
            cancel_requested=bool(row[6]),
            correlation_id=str(row[7]),
            created_at=row[8],
            updated_at=row[9],
            deadline_at=row[10],
            tasks=tasks,
            pending_approvals=approvals,
        )

    @staticmethod
    def _tasks(session: Session, params: dict[str, object]) -> tuple[TaskView, ...]:
        rows = session.execute(
            text(
                "SELECT task_id, name, status, attempt_count, correlation_id "
                "FROM platform.mission_task WHERE mission_id = CAST(:mission_id AS uuid) AND "
                + _SCOPE
                + " ORDER BY name, task_id"
            ),
            params,
        ).all()
        dependencies: dict[UUID, list[UUID]] = {}
        for task_id, depends_on in session.execute(
            text(
                "SELECT task_id, depends_on_task_id FROM platform.mission_task_dependency "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND "
                + _SCOPE
                + " ORDER BY depends_on_task_id"
            ),
            params,
        ).all():
            dependencies.setdefault(task_id, []).append(depends_on)
        return tuple(
            TaskView(
                task_id=r[0],
                name=str(r[1]),
                status=str(r[2]),
                attempt_count=int(r[3]),
                depends_on=tuple(dependencies.get(r[0], ())),
                correlation_id=str(r[4]),
            )
            for r in rows
        )

    @staticmethod
    def _pending_approvals(
        session: Session, params: dict[str, object]
    ) -> tuple[PendingApprovalView, ...]:
        rows = session.execute(
            text(
                "SELECT approval_id, action_summary, expires_at FROM platform.approval "
                "WHERE mission_id = CAST(:mission_id AS uuid) AND "
                + _SCOPE
                + " AND status = 'pending' ORDER BY created_at, approval_id"
            ),
            params,
        ).all()
        return tuple(PendingApprovalView(r[0], _json(r[1]), r[2]) for r in rows)

    def list_events(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, after_sequence: int, limit: int
    ) -> list[EventView] | None:
        params = _params(tenant_id, app_id, mission_id)
        with scoped_transaction(self._engine, tenant_id, app_id) as session:
            if not _exists(session, params):
                return None
            rows: Sequence[Any] = session.execute(
                text(
                    "SELECT event_id, sequence, event_type, correlation_id, actor_kind, payload, "
                    "created_at FROM platform.mission_event "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND "
                    + _SCOPE
                    + " AND sequence > :after_sequence ORDER BY sequence ASC LIMIT :limit"
                ),
                {**params, "after_sequence": after_sequence, "limit": limit},
            ).all()
        return [
            EventView(r[0], int(r[1]), str(r[2]), str(r[3]), str(r[4]), _json(r[5]), r[6])
            for r in rows
        ]

    def list_evidence(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, label: str | None, limit: int
    ) -> list[EvidenceView] | None:
        params = _params(tenant_id, app_id, mission_id)
        with scoped_transaction(self._engine, tenant_id, app_id) as session:
            if not _exists(session, params):
                return None
            rows: Sequence[Any] = session.execute(
                text(
                    "SELECT evidence_id, label, source, locator, checksum, content_ref, "
                    "collected_at, observed_at, fresh_until, confidence, classification, "
                    "provenance, collector FROM platform.evidence_item "
                    "WHERE mission_id = CAST(:mission_id AS uuid) AND "
                    + _SCOPE
                    + " AND (CAST(:label AS text) IS NULL OR label = :label) "
                    "ORDER BY collected_at, evidence_id LIMIT :limit"
                ),
                {**params, "label": label, "limit": limit},
            ).all()
        return [
            EvidenceView(
                evidence_id=r[0],
                label=str(r[1]),
                source=r[2],
                locator=r[3],
                checksum=r[4],
                content_ref=r[5],
                collected_at=r[6],
                observed_at=r[7],
                fresh_until=r[8],
                confidence=None if r[9] is None else str(r[9]),
                classification=r[10],
                provenance=_json(r[11]),
                collector=r[12],
            )
            for r in rows
        ]
