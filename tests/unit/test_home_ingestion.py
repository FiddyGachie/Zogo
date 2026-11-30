from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from zogo_home.ingestion import IngestionService, RateLimitExceeded
from zogo_home.models import Quality, ReadingSource, SensorType
from zogo_home.repositories import HomeState, InMemoryHomeRepository, SensorRegistration

NOW = datetime(2025, 1, 1, tzinfo=UTC)


def _context(tenant_id: UUID) -> RequestContext:
    return RequestContext(
        subject="member",
        issuer="zogo-local",
        tenant_id=tenant_id,
        tenant_name="Test",
        app_id="home",
        role=Role.MEMBER,
        correlation_id="correlation",
    )


def _reading(
    sensor_id: UUID,
    event_id: UUID,
    observed_at: datetime,
    value: str = "1",
) -> dict[str, object]:
    return {
        "event_id": str(event_id),
        "sensor_id": str(sensor_id),
        "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
        "value": value,
        "unit": "bool",
        "quality": Quality.GOOD.value,
        "source": ReadingSource.SIMULATOR.value,
        "simulated": True,
    }


def _state() -> tuple[HomeState, SensorRegistration]:
    tenant_id, household_id, sensor_id, zone_id = uuid4(), uuid4(), uuid4(), uuid4()
    state = HomeState()
    state.households[household_id] = {"household_id": str(household_id)}
    sensor = SensorRegistration(
        sensor_id=sensor_id,
        household_id=household_id,
        zone_id=str(zone_id),
        sensor_ref="leak",
        sensor_type=SensorType.WATER_LEAK,
    )
    state.sensors[sensor_id] = sensor
    return state, sensor


def test_repository_partitions_state_by_server_scope() -> None:
    repository = InMemoryHomeRepository()
    tenant_a, tenant_b = uuid4(), uuid4()
    state_a = repository.state_for(_context(tenant_a), "home")
    assert state_a is repository.state_for(_context(tenant_a), "home")
    assert state_a is not repository.state_for(_context(tenant_b), "home")
    with pytest.raises(ValueError, match="home_app_scope_required"):
        repository.state_for(_context(tenant_a), "cloud")


def test_ingestion_is_idempotent_and_rejects_event_id_conflicts() -> None:
    state, sensor = _state()
    event_id = uuid4()
    reading = _reading(sensor.sensor_id, event_id, NOW)
    service = IngestionService()

    accepted = service.ingest([reading], state=state, now=NOW, correlation_id="first")
    duplicate = service.ingest([reading], state=state, now=NOW, correlation_id="second")
    conflict = service.ingest(
        [_reading(sensor.sensor_id, event_id, NOW, value="0")],
        state=state,
        now=NOW,
        correlation_id="third",
    )

    assert accepted["results"][0]["status"] == "accepted"
    assert duplicate["results"][0]["status"] == "duplicate"
    assert conflict["results"][0]["error_code"] == "event_id_conflict"
    assert len(state.readings) == 1


def test_ingestion_reports_timing_and_registration_rejections() -> None:
    state, sensor = _state()
    service = IngestionService()
    results = service.ingest(
        [
            _reading(sensor.sensor_id, uuid4(), NOW - timedelta(seconds=3601)),
            _reading(sensor.sensor_id, uuid4(), NOW + timedelta(seconds=31)),
            _reading(uuid4(), uuid4(), NOW),
        ],
        state=state,
        now=NOW,
        correlation_id="timing",
    )["results"]
    assert [row["error_code"] for row in results] == [
        "reading_too_old",
        "reading_in_future",
        "sensor_not_found",
    ]


def test_ingestion_marks_out_of_order_readings_and_enforces_rate_limits() -> None:
    state, sensor = _state()
    service = IngestionService()
    first = service.ingest(
        [_reading(sensor.sensor_id, uuid4(), NOW + timedelta(seconds=3))],
        state=state,
        now=NOW + timedelta(seconds=3),
        correlation_id="ordered",
    )
    second = service.ingest(
        [_reading(sensor.sensor_id, uuid4(), NOW + timedelta(seconds=2))],
        state=state,
        now=NOW + timedelta(seconds=3),
        correlation_id="out-of-order",
    )
    assert first["results"][0]["status"] == second["results"][0]["status"] == "accepted"
    assert state.sensor_readings[sensor.sensor_id][-1].out_of_order is True

    with pytest.raises(RateLimitExceeded):
        service.ingest(
            [_reading(sensor.sensor_id, uuid4(), NOW + timedelta(seconds=4))],
            state=state,
            now=NOW + timedelta(seconds=4),
            correlation_id="limited",
            rate_sensor_per_minute=1,
        )
