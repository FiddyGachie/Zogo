from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from zogo_home.claims import DISCLAIMER_TEXT, SIMULATION_BANNER, first_match
from zogo_home.containment import (
    DeviceSnapshot,
    IncidentSnapshot,
    containment_precondition,
)
from zogo_home.models import (
    DeviceType,
    HazardType,
    Quality,
    ReadingSource,
    SensorReading,
    SensorType,
    Severity,
)
from zogo_home.tools import HOME_READ_TOOL_NAMES, HOME_TOOL_NAMES


def test_home_tool_names_and_simulation_labels() -> None:
    assert len(HOME_TOOL_NAMES) == 7
    assert len(HOME_READ_TOOL_NAMES) == 6
    assert "home_valve_close" in HOME_TOOL_NAMES
    assert first_match(SIMULATION_BANNER) is None
    assert first_match(DISCLAIMER_TEXT) is None


def test_home_precondition_scope() -> None:
    device = DeviceSnapshot(
        device_id=UUID(int=1),
        device_type=DeviceType.WATER_SHUTOFF_VALVE,
        status="active",
        zone_ids=frozenset({"basement"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
    )
    incident = IncidentSnapshot(
        incident_id=UUID(int=2),
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        status="open",
    )
    assert (
        containment_precondition(
            device,
            incident,
            SensorReading(
                event_id=UUID(int=3),
                sensor_id=UUID(int=4),
                sensor_ref="valve",
                sensor_type=SensorType.VALVE_POSITION,
                observed_at=datetime(2025, 1, 1, tzinfo=UTC),
                value=Decimal("0"),
                unit="bool",
                quality=Quality.GOOD,
                source=ReadingSource.SIMULATOR,
                simulated=True,
                checksum="0" * 64,
            ),
            datetime(2025, 1, 1, tzinfo=UTC),
        )
        is None
    )
