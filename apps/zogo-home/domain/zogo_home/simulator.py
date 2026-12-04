"""Pure deterministic scenario parser and virtual-clock stream generator."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

from .models import FailureMode, Quality, ReadingIn, ReadingSource, Scenario, SensorReading
from .namespace import ZOGO_HOME_NAMESPACE
from .prng import derive_noise
from .readings import checksum

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"


def load_scenario(path: Path) -> Scenario:
    return Scenario.model_validate_json(path.read_text(encoding="utf-8"))


def print_scenario(scenario: Scenario) -> bytes:
    data = scenario.model_dump(mode="json")
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _event_time(start: datetime, offset: int) -> datetime:
    return (start.astimezone(UTC) + timedelta(seconds=offset)).replace(microsecond=0)


def generate_stream(
    scenario: Scenario,
    seed: int,
    failure_mode: FailureMode,
    simulation_id: UUID,
    start: datetime,
    from_seconds: int,
    to_seconds: int,
    *,
    valve_state: str = "open",
) -> list[SensorReading]:
    """Generate an interval without wall-clock, environment, database or network access."""
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("simulation_start_must_be_timezone_aware")
    if from_seconds < 0 or to_seconds < from_seconds:
        raise ValueError("invalid_simulation_interval")
    rows: list[SensorReading] = []
    for index, step in enumerate(scenario.steps):
        if not (
            from_seconds < step.t_offset_seconds <= to_seconds
            or from_seconds == 0
            and step.t_offset_seconds == 0
        ):
            continue
        sensor_id = uuid5(ZOGO_HOME_NAMESPACE, f"{simulation_id}:{step.sensor_ref}")
        event_id = uuid5(ZOGO_HOME_NAMESPACE, f"{simulation_id}:{step.sensor_ref}:{index}")
        value = step.value + derive_noise(seed, step.sensor_ref, index, step.noise_bound)
        if step.sensor_type.value in {"flow_rate", "gas_flow"} and valve_state == "closed":
            value = Decimal(0)
        elif step.sensor_type.value == "valve_position":
            value = Decimal(1 if valve_state == "closed" else 0)
        if (
            failure_mode is FailureMode.VALVE_STUCK_OPEN
            and step.sensor_type.value == "valve_position"
        ):
            value = Decimal(0)
        value = value.quantize(Decimal("0.0001"))
        observed_at = _event_time(start, step.t_offset_seconds)
        payload = ReadingIn(
            event_id=event_id,
            sensor_id=sensor_id,
            observed_at=observed_at.isoformat().replace("+00:00", "Z"),
            value=value,
            unit=step.unit,
            quality=Quality.GOOD,
            source=ReadingSource.SIMULATOR,
            simulated=True,
        )
        rows.append(
            SensorReading(
                event_id=event_id,
                sensor_id=sensor_id,
                sensor_ref=step.sensor_ref,
                sensor_type=step.sensor_type,
                observed_at=observed_at,
                value=value,
                unit=step.unit,
                simulated=True,
                checksum=checksum(payload),
            )
        )
    return sorted(rows, key=lambda row: (row.observed_at, str(row.event_id)))


def canonical_stream_json(rows: list[SensorReading]) -> bytes:
    return json.dumps(
        [
            row.model_dump(
                mode="json",
                exclude={
                    "received_at",
                    "effective_at",
                    "correlation_id",
                    "clock_skew_adjusted",
                    "out_of_order",
                },
            )
            for row in rows
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
