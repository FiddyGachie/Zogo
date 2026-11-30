"""Read models and the read port of the mission API (R20.1 to R20.6).

Every method is bound to a tenant and an app that the API took from the Request_Context. A mission
of another tenant or app is reported as ``None``, the same as a mission that does not exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID

EVIDENCE_LABELS = ("observed", "reported", "inferred", "assumed", "disputed")


@dataclass(frozen=True)
class TaskView:
    task_id: UUID
    name: str
    status: str
    attempt_count: int
    depends_on: tuple[UUID, ...]
    correlation_id: str


@dataclass(frozen=True)
class PendingApprovalView:
    approval_id: UUID
    action_summary: dict[str, object]
    expires_at: datetime


@dataclass(frozen=True)
class MissionDetail:
    mission_id: UUID
    mission_type: str
    app_id: str
    objective: str
    state: str
    state_reason: str
    cancel_requested: bool
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    deadline_at: datetime
    tasks: tuple[TaskView, ...] = field(default_factory=tuple)
    pending_approvals: tuple[PendingApprovalView, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class EventView:
    event_id: UUID
    sequence: int
    event_type: str
    correlation_id: str
    actor_kind: str
    payload: dict[str, object]
    created_at: datetime


@dataclass(frozen=True)
class EvidenceView:
    evidence_id: UUID
    label: str
    source: str | None
    locator: str | None
    checksum: str | None
    content_ref: str | None
    collected_at: datetime
    observed_at: datetime | None
    fresh_until: datetime | None
    confidence: str | None
    classification: str | None
    provenance: dict[str, object]
    collector: str | None


class MissionReader(Protocol):
    """Blocking reads, each in one scoped transaction. ``None`` means not found in this scope."""

    def get_mission(
        self, tenant_id: UUID, app_id: str, mission_id: UUID
    ) -> MissionDetail | None: ...

    def list_events(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, after_sequence: int, limit: int
    ) -> list[EventView] | None: ...

    def list_evidence(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, label: str | None, limit: int
    ) -> list[EvidenceView] | None: ...
