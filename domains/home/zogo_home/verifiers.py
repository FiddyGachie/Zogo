"""Pure, persisted-record containment verifiers."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from .containment import VerificationResult, aggregate_verification
from .models import Quality, SensorReading
from .readings import SENSOR_CATALOG


def counting_readings(
    readings: Iterable[SensorReading],
    *,
    sensor_ref: str,
    applied_at: datetime,
    now: datetime,
    settle_seconds: int = 5,
    window_seconds: int = 120,
) -> list[SensorReading]:
    selected = []
    lower = applied_at + timedelta(seconds=settle_seconds)
    upper = applied_at + timedelta(seconds=window_seconds)
    for reading in readings:
        if (
            reading.sensor_ref == sensor_ref
            and reading.quality is Quality.GOOD
            and reading.simulated
            and lower < reading.observed_at <= upper
            and (now - reading.observed_at).total_seconds()
            <= SENSOR_CATALOG[reading.sensor_type].max_age_seconds
        ):
            selected.append(reading)
    return sorted(selected, key=lambda row: (row.observed_at, str(row.event_id)))


def verdict_valve_closed(
    readings: list[SensorReading],
    *,
    min_position: int = 2,
) -> VerificationResult:
    if len(readings) < min_position:
        return VerificationResult("skipped", "insufficient_fresh_readings")
    if all(row.value == 1 for row in readings[-min_position:]):
        return VerificationResult("passed")
    return VerificationResult("failed", "valve_position_not_closed")


def verdict_flow_stopped(
    readings: list[SensorReading],
    *,
    min_flow: int = 3,
    flow_max: float = 0.5,
) -> VerificationResult:
    if len(readings) < min_flow:
        return VerificationResult("skipped", "insufficient_fresh_readings")
    if all(float(row.value) < flow_max for row in readings[-min_flow:]):
        return VerificationResult("passed")
    return VerificationResult("failed", "flow_not_stopped")


def verdict_readback_fresh(
    cited: list[SensorReading],
    *,
    applied_at: datetime,
    settle_seconds: int = 5,
) -> VerificationResult:
    if not cited:
        return VerificationResult("skipped", "insufficient_fresh_readings")
    lower = applied_at + timedelta(seconds=settle_seconds)
    if all(row.observed_at > lower for row in cited):
        return VerificationResult("passed")
    return VerificationResult("failed", "readback_stale")
