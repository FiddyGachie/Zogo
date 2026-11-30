"""Ports implemented by mission-core and worker code."""

from __future__ import annotations

from typing import Protocol


class RunStore(Protocol):
    async def insert_started(self, **kwargs: object) -> None: ...
    async def end_once(self, **kwargs: object) -> None: ...


class InvocationStore(Protocol):
    async def insert(self, **kwargs: object) -> object: ...


class EventSink(Protocol):
    async def append(self, event_type: str, payload: dict[str, object]) -> None: ...


class EvidenceLookup(Protocol):
    async def resolve(self, evidence_id: str) -> bool: ...


class MissionScopeCheck(Protocol):
    async def validate(self, tenant_id: str, app_id: str, mission_id: str) -> bool: ...
