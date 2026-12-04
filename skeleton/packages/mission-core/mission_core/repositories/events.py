"""Mission event and audit append-only repository helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class MissionEvent:
    mission_id: UUID
    sequence: int
    event_type: str
    correlation_id: str
    actor_issuer: str
    actor: str
    actor_kind: str
    payload: dict[str, object]


class MissionEventStore(Protocol):
    def append(self, event: MissionEvent) -> MissionEvent: ...
