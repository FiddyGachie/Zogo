"""Simulator capability discovery and precondition helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid5

from .containment import (
    DeviceSnapshot,
    IncidentSnapshot,
    containment_precondition,
)
from .models import SensorReading
from .namespace import ZOGO_HOME_NAMESPACE


@dataclass(frozen=True)
class CapabilityRecord:
    capability_id: UUID
    tenant_id: str
    app_id: str
    device_id: UUID
    capability: str
    precondition_codes: tuple[str, ...]
    discovered_by: str
    discovered_at: datetime
    simulated: bool = True


class DeviceCapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[tuple[str, str, UUID, str], CapabilityRecord] = {}

    def discover(
        self,
        *,
        tenant_id: str,
        device: DeviceSnapshot,
        discovered_at: datetime,
        app_id: str = "home",
    ) -> tuple[str, ...]:
        if app_id != "home":
            raise ValueError("home_app_scope_required")
        if not device.simulated:
            return ()
        capabilities = (
            ("close_valve",)
            if device.device_type.value
            in {
                "water_shutoff_valve",
                "gas_shutoff_valve",
            }
            else ()
        )
        key_prefix = (str(tenant_id), app_id, device.device_id)
        for key in tuple(self._capabilities):
            if key[:3] == key_prefix:
                del self._capabilities[key]
        for capability in capabilities:
            record = CapabilityRecord(
                capability_id=uuid5(
                    ZOGO_HOME_NAMESPACE,
                    f"{tenant_id}:{app_id}:{device.device_id}:{capability}",
                ),
                tenant_id=str(tenant_id),
                app_id=app_id,
                device_id=device.device_id,
                capability=capability,
                precondition_codes=(
                    "device_active",
                    "device_online",
                    "valve_currently_open",
                    "incident_actionable",
                    "hazard_matches_device",
                    "device_serves_zone",
                ),
                discovered_by="simulator",
                discovered_at=discovered_at,
                simulated=True,
            )
            self._capabilities[(*key_prefix, capability)] = record
        return capabilities

    def get(
        self,
        tenant_id: str,
        device_id: UUID,
        *,
        app_id: str = "home",
    ) -> tuple[CapabilityRecord, ...]:
        if app_id != "home":
            raise ValueError("home_app_scope_required")
        return tuple(
            self._capabilities[key]
            for key in sorted(self._capabilities, key=lambda item: item[3])
            if key[:3] == (str(tenant_id), app_id, device_id)
        )


def check_preconditions(
    device: DeviceSnapshot,
    incident: IncidentSnapshot,
    valve_reading: SensorReading | None,
    now: datetime,
) -> str | None:
    return containment_precondition(device, incident, valve_reading, now)
