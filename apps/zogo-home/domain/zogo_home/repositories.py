"""In-memory Home repository for local and test simulations only.

Production requests must use the per-app database repository. This adapter is intentionally
scoped by the server-derived tenant and the fixed Home app id so local tests cannot cross either
boundary accidentally.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import RLock
from typing import Any
from uuid import UUID

from platform_core.request_context import RequestContext

from .models import SensorReading, SensorType
from .rules import RuleState


@dataclass(frozen=True)
class SensorRegistration:
    sensor_id: UUID
    household_id: UUID
    zone_id: str
    sensor_ref: str
    sensor_type: SensorType
    status: str = "active"
    simulated: bool = True


@dataclass
class HomeState:
    households: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    sensors: dict[UUID, SensorRegistration] = field(default_factory=dict)
    readings: dict[UUID, SensorReading] = field(default_factory=dict)
    sensor_readings: dict[UUID, list[SensorReading]] = field(default_factory=dict)
    rule_states: dict[str, tuple[RuleState, ...]] = field(default_factory=dict)
    incidents: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    incident_index: dict[tuple[UUID, str, str], UUID] = field(default_factory=dict)
    simulations: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    rate_events: dict[str, list[Any]] = field(default_factory=dict)


class InMemoryHomeRepository:
    """A process-local simulator store, never a production persistence adapter."""

    def __init__(self) -> None:
        self._states: dict[tuple[UUID, str], HomeState] = {}
        self._lock = RLock()

    def state_for(self, ctx: RequestContext, app_id: str) -> HomeState:
        if app_id != "home" or (ctx.app_id is not None and ctx.app_id != "home"):
            raise ValueError("home_app_scope_required")
        key = (ctx.tenant_id, app_id)
        with self._lock:
            return self._states.setdefault(key, HomeState())


def create_home_store() -> InMemoryHomeRepository:
    return InMemoryHomeRepository()
