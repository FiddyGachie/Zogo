"""Narrow simulated valve provider, approval gate and independent readback checks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final, Literal, Protocol
from uuid import UUID, uuid5

from agent_runtime.tools.invoker_ports import DefinitiveAdapterError
from mission_core.domain.identity import IdentityKey, same_identity
from pydantic import BaseModel, ConfigDict

from .clock import Clock
from .models import (
    DeviceType,
    FailureMode,
    HazardType,
    Quality,
    SensorReading,
    Severity,
)
from .namespace import ZOGO_HOME_NAMESPACE
from .readings import SENSOR_CATALOG

CAPABILITY: Final[Literal["close_valve"]] = "close_valve"
PRECONDITION_CODES = (
    "device_active",
    "device_online",
    "valve_currently_open",
    "incident_actionable",
    "hazard_matches_device",
    "device_serves_zone",
)


@dataclass(frozen=True)
class DeviceSnapshot:
    device_id: UUID
    device_type: DeviceType
    status: Literal["active", "disabled"]
    zone_ids: frozenset[str]
    capabilities: frozenset[str]
    online: bool
    valve_sensor_id: UUID | None = None
    simulated: Literal[True] = True


@dataclass(frozen=True)
class IncidentSnapshot:
    incident_id: UUID
    hazard_type: HazardType
    severity: Severity
    zone_id: str
    status: Literal["open", "acknowledged", "resolved", "dismissed"]
    simulated: Literal[True] = True


def containment_precondition(
    device: DeviceSnapshot,
    incident: IncidentSnapshot,
    valve_reading: SensorReading | None,
    now: datetime,
) -> str | None:
    """Return the first denial reason in a fixed order; never accept caller-supplied scope."""
    if CAPABILITY not in device.capabilities:
        return "capability_not_supported"
    if device.status != "active":
        return "device_disabled"
    if not device.online:
        return "device_offline"
    if (
        valve_reading is None
        or valve_reading.quality is not Quality.GOOD
        or not valve_reading.simulated
        or valve_reading.sensor_type.value != "valve_position"
        or device.valve_sensor_id is not None
        and valve_reading.sensor_id != device.valve_sensor_id
        or (now - valve_reading.observed_at).total_seconds()
        > SENSOR_CATALOG[valve_reading.sensor_type].max_age_seconds
        or valve_reading.value != 0
    ):
        return "valve_not_open"
    if incident.status not in {"open", "acknowledged"}:
        return "incident_not_actionable"
    expected = {
        HazardType.WATER_LEAK: DeviceType.WATER_SHUTOFF_VALVE,
        HazardType.GAS_LEAK: DeviceType.GAS_SHUTOFF_VALVE,
    }.get(incident.hazard_type)
    if expected is None:
        return "no_actuator_available"
    if device.device_type is not expected:
        return "device_scope_mismatch"
    if incident.zone_id not in device.zone_ids:
        return "device_scope_mismatch"
    return None


class CloseValveParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: UUID
    capability: Literal["close_valve"] = CAPABILITY
    incident_id: UUID
    simulated: Literal[True] = True


@dataclass(frozen=True)
class CloseValveAction:
    device_id: UUID
    incident_id: UUID
    capability: Literal["close_valve"] = CAPABILITY
    simulated: Literal[True] = True


@dataclass(frozen=True)
class SimulatedReceipt:
    receipt_id: UUID
    device_id: UUID
    operation: Literal["close_valve"]
    status: Literal["accepted"]
    applied_at: datetime
    idempotency_key: str
    simulated: Literal[True] = True


class ProviderError(Exception):
    status_code = 503

    def __init__(self) -> None:
        super().__init__("simulator_provider_error")


class DeviceActionProvider(Protocol):
    provider_id: str

    async def discover_capabilities(self, device: DeviceSnapshot) -> tuple[str, ...]: ...

    async def execute(
        self,
        action: CloseValveAction,
        idempotency_key: str,
        *,
        fenced_tx_factory: Callable[[], AbstractContextManager[object]] | None,
    ) -> SimulatedReceipt: ...

    def read_state(self, device_id: UUID) -> str: ...


class SimulatorActionProvider:
    provider_id = "simulator"

    def __init__(self, clock: Clock, failure_mode: FailureMode = FailureMode.NONE) -> None:
        self._clock = clock
        self._failure_mode = failure_mode
        self._states: dict[UUID, str] = {}
        self._devices: dict[UUID, DeviceSnapshot] = {}
        self._receipts: dict[str, SimulatedReceipt] = {}
        self._lock = asyncio.Lock()
        self.call_count = 0

    def register_device(self, device: DeviceSnapshot, initial_state: str = "open") -> None:
        if not device.simulated:
            return
        if initial_state not in {"open", "closed"}:
            raise ValueError("invalid_valve_state")
        self._devices[device.device_id] = device
        self._states[device.device_id] = initial_state

    def discover_capabilities(self, device: DeviceSnapshot) -> tuple[str, ...]:
        if device.simulated and device.device_type in {
            DeviceType.WATER_SHUTOFF_VALVE,
            DeviceType.GAS_SHUTOFF_VALVE,
        }:
            return (CAPABILITY,)
        return ()

    async def execute(
        self,
        action: CloseValveAction,
        idempotency_key: str,
        *,
        fenced_tx_factory: Callable[[], AbstractContextManager[object]] | None,
    ) -> SimulatedReceipt:
        if not action.simulated:
            raise DefinitiveAdapterError("simulated_action_required")
        if action.capability != CAPABILITY:
            raise DefinitiveAdapterError("capability_not_supported")
        if fenced_tx_factory is None:
            raise DefinitiveAdapterError("fenced_tx_unavailable")
        async with self._lock:
            existing = self._receipts.get(idempotency_key)
            if existing is not None:
                return existing
            device = self._devices.get(action.device_id)
            if (
                device is None
                or not device.simulated
                or device.device_type
                not in {DeviceType.WATER_SHUTOFF_VALVE, DeviceType.GAS_SHUTOFF_VALVE}
                or CAPABILITY not in self.discover_capabilities(device)
                or CAPABILITY not in device.capabilities
            ):
                raise DefinitiveAdapterError("capability_not_supported")
            if device.status != "active":
                raise DefinitiveAdapterError("device_disabled")
            self.call_count += 1
            if self._failure_mode is FailureMode.DEVICE_TIMEOUT:
                raise TimeoutError("simulator_provider_timeout")
            if self._failure_mode is FailureMode.PROVIDER_ERROR:
                raise ProviderError()
            previous_state = self._states[action.device_id]
            try:
                with fenced_tx_factory():
                    if self._failure_mode is FailureMode.NONE:
                        self._states[action.device_id] = "closed"
                    receipt = SimulatedReceipt(
                        receipt_id=uuid5(ZOGO_HOME_NAMESPACE, idempotency_key),
                        device_id=action.device_id,
                        operation=CAPABILITY,
                        status="accepted",
                        applied_at=self._clock.now(),
                        idempotency_key=idempotency_key,
                    )
                    self._receipts[idempotency_key] = receipt
                return receipt
            except BaseException:
                self._states[action.device_id] = previous_state
                self._receipts.pop(idempotency_key, None)
                raise

    def read_state(self, device_id: UUID) -> str:
        return self._states.get(device_id, "open")


@dataclass(frozen=True)
class ApprovalSnapshot:
    status: Literal["pending", "approved", "denied", "expired"]
    requester: IdentityKey
    approver: IdentityKey | None
    expires_at: datetime
    action_hash: str


def approval_gate(
    approval: ApprovalSnapshot,
    approver: IdentityKey,
    now: datetime,
    action_hash: str,
    *,
    allow_self_approval: bool = False,
) -> str | None:
    if approval.status != "approved":
        return "approval_required"
    if approval.expires_at <= now:
        return "approval_expired"
    if approval.action_hash != action_hash:
        return "action_hash_mismatch"
    if not allow_self_approval and same_identity(approval.requester, approver):
        return "self_approval_forbidden"
    if approval.approver is None or not same_identity(approval.approver, approver):
        return "approver_identity_mismatch"
    return None


@dataclass(frozen=True)
class VerificationResult:
    result: Literal["passed", "failed", "skipped"]
    reason: str | None = None


def verify_readback(
    readings: Iterable[SensorReading],
    *,
    applied_at: datetime | None,
    now: datetime,
    flow_sensor: str,
    valve_sensor: str,
    flow_threshold: float = 0.5,
    min_flow: int = 3,
    min_position: int = 2,
    settle_seconds: int = 5,
    window_seconds: int = 120,
) -> dict[str, VerificationResult]:
    if applied_at is None:
        skipped = VerificationResult("skipped", "receipt_time_missing")
        return {
            "home.valve_closed_confirmed": skipped,
            "home.flow_stopped": skipped,
            "home.readback_fresh": skipped,
        }
    fresh: list[SensorReading] = []
    for reading in readings:
        age = max(0.0, (now - reading.observed_at).total_seconds())
        if (
            reading.quality is Quality.GOOD
            and reading.simulated
            and applied_at + timedelta(seconds=settle_seconds)
            < reading.observed_at
            <= applied_at + timedelta(seconds=window_seconds)
            and age <= SENSOR_CATALOG[reading.sensor_type].max_age_seconds
        ):
            fresh.append(reading)
    flow = sorted(
        (r for r in fresh if r.sensor_ref == flow_sensor),
        key=lambda r: (r.observed_at, str(r.event_id)),
    )
    position = sorted(
        (r for r in fresh if r.sensor_ref == valve_sensor),
        key=lambda r: (r.observed_at, str(r.event_id)),
    )
    flow_result = (
        VerificationResult("skipped", "insufficient_fresh_readings")
        if len(flow) < min_flow
        else VerificationResult(
            "passed"
            if all(float(row.value) < flow_threshold for row in flow[-min_flow:])
            else "failed",
            (
                None
                if all(float(row.value) < flow_threshold for row in flow[-min_flow:])
                else "flow_not_stopped"
            ),
        )
    )
    position_result = (
        VerificationResult("skipped", "insufficient_fresh_readings")
        if len(position) < min_position
        else VerificationResult(
            "passed" if all(row.value == 1 for row in position[-min_position:]) else "failed",
            (
                None
                if all(row.value == 1 for row in position[-min_position:])
                else "valve_position_not_closed"
            ),
        )
    )
    cited = flow[-min_flow:] + position[-min_position:]
    freshness = (
        VerificationResult("skipped", "insufficient_fresh_readings")
        if not cited
        else VerificationResult(
            "passed"
            if all(
                row.observed_at > applied_at + timedelta(seconds=settle_seconds) for row in cited
            )
            else "failed",
            None,
        )
    )
    return {
        "home.valve_closed_confirmed": position_result,
        "home.flow_stopped": flow_result,
        "home.readback_fresh": freshness,
    }


PROVIDERS: Final[dict[str, object]] = {"simulator": SimulatorActionProvider}


@dataclass(frozen=True)
class HomeFeatureFlags:
    containment_enabled: bool = True
    containment_reason: str | None = None


def validate_action_provider(provider_name: str) -> str:
    if provider_name != "simulator":
        raise DefinitiveAdapterError("provider_not_supported")
    return "simulator"


@dataclass(frozen=True)
class ReadbackCriteria:
    applied_at: datetime | None
    settle_seconds: int = 5
    window_seconds: int = 120
    min_flow: int = 3
    min_position: int = 2
    flow_max: Decimal = Decimal("0.5")


def containment_status(
    mission_state: str,
    *,
    state_reason: str | None = None,
    intent_status: str | None = None,
    has_containment: bool = True,
) -> str:
    if not has_containment:
        return "none"
    if mission_state == "awaiting_approval":
        return "awaiting_approval"
    if mission_state == "running":
        return "verifying" if intent_status in {"confirmed_applied", "receipted"} else "executing"
    if mission_state == "verifying":
        return "verifying"
    if mission_state == "succeeded":
        return "verified_contained"
    if mission_state == "needs_attention":
        return "needs_attention"
    if mission_state == "cancelled":
        return "cancelled"
    if mission_state == "failed":
        if state_reason == "verification_failed":
            return "verification_failed"
        if state_reason in {"approval_denied", "approval_expired"}:
            return "denied"
        return "action_failed"
    return "none"


def aggregate_verification(results: dict[str, VerificationResult]) -> str:
    required = (
        "home.valve_closed_confirmed",
        "home.flow_stopped",
        "home.readback_fresh",
    )
    if any(results.get(rule) is None for rule in required):
        return "needs_attention"
    if any(results[rule].result == "failed" for rule in required):
        return "verification_failed"
    if any(results[rule].result != "passed" for rule in required):
        return "needs_attention"
    return "verified_contained"
