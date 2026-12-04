from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4, uuid5

import pytest
from agent_runtime.tools.invoker_ports import DefinitiveAdapterError
from mission_core.domain.identity import IdentityKey
from zogo_home.claims import DISCLAIMER_TEXT, SIMULATION_BANNER, first_match, guard
from zogo_home.clock import VirtualClock
from zogo_home.containment import (
    ApprovalSnapshot,
    CloseValveAction,
    DeviceSnapshot,
    IncidentSnapshot,
    SimulatorActionProvider,
    aggregate_verification,
    approval_gate,
    containment_precondition,
    verify_readback,
)
from zogo_home.models import (
    DeviceType,
    FailureMode,
    HazardType,
    Quality,
    ReadingIn,
    ReadingSource,
    SensorReading,
    SensorType,
    Severity,
)
from zogo_home.namespace import ZOGO_HOME_NAMESPACE
from zogo_home.privacy import find_forbidden_field, personal_data_kind, sanitize_text
from zogo_home.readings import checksum, validate_reading
from zogo_home.rules import evaluate_rules
from zogo_home.simulator import canonical_stream_json, generate_stream, load_scenario

SCENARIO_ROOT = Path(__file__).resolve().parents[2] / "apps" / "zogo-home" / "domain" / "scenarios"
START = datetime(2025, 1, 1, tzinfo=UTC)


def _reading(
    sensor_type: SensorType,
    value: int | str,
    observed_at: datetime,
    *,
    sensor_ref: str,
    quality: Quality = Quality.GOOD,
    sensor_id: UUID | None = None,
) -> SensorReading:
    event_id = uuid4()
    return SensorReading(
        event_id=event_id,
        sensor_id=sensor_id or uuid4(),
        sensor_ref=sensor_ref,
        sensor_type=sensor_type,
        observed_at=observed_at,
        value=Decimal(value),
        unit="l_per_min" if sensor_type in {SensorType.FLOW_RATE, SensorType.GAS_FLOW} else "bool",
        quality=quality,
        simulated=True,
        checksum="0" * 64,
    )


def test_virtual_clock_requires_aware_time_and_advances_deterministically() -> None:
    clock = VirtualClock(START)
    assert clock.advance(5) == START + timedelta(seconds=5)
    assert clock.now() == START + timedelta(seconds=5)
    with pytest.raises(ValueError, match="clock_start_must_be_timezone_aware"):
        VirtualClock(datetime(2025, 1, 1))
    with pytest.raises(ValueError, match="advance_too_small"):
        clock.advance(0)


def test_reading_validation_and_checksum_are_canonical() -> None:
    raw = ReadingIn(
        event_id=UUID(int=1),
        sensor_id=UUID(int=2),
        observed_at="2025-01-01T00:00:00Z",
        value=Decimal("1"),
        unit="bool",
        quality=Quality.GOOD,
        source=ReadingSource.SIMULATOR,
        simulated=True,
    )
    assert validate_reading(raw, SensorType.WATER_LEAK) is None
    assert validate_reading(raw.model_copy(update={"unit": "percent"}), SensorType.WATER_LEAK) == (
        "unit_mismatch"
    )
    assert checksum(raw) == checksum(raw.model_copy(update={"value": Decimal("1.00000")}))
    with pytest.raises(ValueError, match="simulated_flag_mismatch"):
        ReadingIn(
            event_id=UUID(int=1),
            sensor_id=UUID(int=2),
            observed_at="2025-01-01T00:00:00Z",
            value=Decimal("1"),
            unit="bool",
            quality=Quality.GOOD,
            source=ReadingSource.SIMULATOR,
            simulated=False,
        )


def test_simulation_replays_exact_bytes_and_does_not_repeat_interval_boundary() -> None:
    scenario = load_scenario(SCENARIO_ROOT / "water_leak_basement_v1.json")
    simulation_id = UUID(int=44)
    first = generate_stream(scenario, 7, FailureMode.NONE, simulation_id, START, 0, 30)
    repeated = generate_stream(scenario, 7, FailureMode.NONE, simulation_id, START, 0, 30)
    second_interval = generate_stream(scenario, 7, FailureMode.NONE, simulation_id, START, 30, 60)
    assert [row.model_dump(mode="json") for row in first] == [
        row.model_dump(mode="json") for row in repeated
    ]
    assert all(row.simulated is True for row in first)
    assert all(row.observed_at > START + timedelta(seconds=30) for row in second_interval)
    assert not ({row.event_id for row in first} & {row.event_id for row in second_interval})


def test_rules_correlate_consecutive_leak_and_flow_readings() -> None:
    scenario = load_scenario(SCENARIO_ROOT / "water_leak_basement_v1.json")
    readings = generate_stream(scenario, 1, FailureMode.NONE, UUID(int=3), START, 0, 60)
    outcome = evaluate_rules(readings, START + timedelta(seconds=60), zone_id="basement")
    assert len(outcome.incidents) == 1
    assert outcome.incidents[0].hazard_type is HazardType.WATER_LEAK
    assert outcome.incidents[0].severity is Severity.HIGH
    assert outcome.incidents[0].signal_rule_ids == ("HW-01", "HW-02")


def test_rules_reject_degraded_stale_and_non_simulated_readings() -> None:
    base = _reading(SensorType.WATER_LEAK, 1, START, sensor_ref="leak")
    not_usable = [
        base.model_copy(update={"quality": Quality.DEGRADED}),
        base.model_copy(update={"observed_at": START - timedelta(minutes=10)}),
        base.model_copy(update={"simulated": False}),
    ]
    outcome = evaluate_rules(not_usable, START, zone_id="z")
    assert not any(state.active for state in outcome.states)
    assert outcome.incidents == ()


def test_privacy_helpers_reject_nested_fields_and_personal_data() -> None:
    assert find_forbidden_field({"notes": [{"contact": {"phone": "redacted"}}]}) == (
        "notes[0].contact.phone"
    )
    assert personal_data_kind("contact alice@example.com") == "email"
    assert personal_data_kind("call 206-555-1212") == "telephone"
    assert sanitize_text("safe\x00 text", 40) == "safe\ufffd text"
    with pytest.raises(ValueError, match="validation_error"):
        sanitize_text("hidden\u202e", 40)


def test_claims_guard_uses_only_exact_disclaimer_exemptions() -> None:
    assert first_match(SIMULATION_BANNER) is None
    assert first_match(DISCLAIMER_TEXT) is None
    result = guard("The valve really closed.", "SIMULATED action")
    assert result.explanation_unavailable
    assert result.text == "SIMULATED action"
    assert first_match("Contains no personal claims") is None


def test_containment_precondition_checks_device_and_hazard_scope() -> None:
    valve_id = UUID(int=81)
    device = DeviceSnapshot(
        device_id=UUID(int=80),
        device_type=DeviceType.WATER_SHUTOFF_VALVE,
        status="active",
        zone_ids=frozenset({"basement"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
        valve_sensor_id=valve_id,
    )
    incident = IncidentSnapshot(
        incident_id=UUID(int=82),
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        status="open",
    )
    reading = _reading(SensorType.VALVE_POSITION, 0, START, sensor_ref="valve", sensor_id=valve_id)
    assert containment_precondition(device, incident, reading, START) is None
    assert (
        containment_precondition(
            replace(device, zone_ids=frozenset({"kitchen"})),
            incident,
            reading,
            START,
        )
        == "device_scope_mismatch"
    )
    assert (
        containment_precondition(
            device,
            replace(incident, hazard_type=HazardType.FIRE_SMOKE),
            reading,
            START,
        )
        == "no_actuator_available"
    )
    assert containment_precondition(device, incident, None, START) == "valve_not_open"


def test_approval_gate_enforces_action_binding_expiry_and_distinct_identity() -> None:
    requester = IdentityKey("issuer", "requester")
    approver = IdentityKey("issuer", "approver")
    approval = ApprovalSnapshot("approved", requester, approver, START + timedelta(minutes=5), "h")
    assert approval_gate(approval, approver, START, "h") is None
    assert approval_gate(approval, requester, START, "h") == "self_approval_forbidden"
    assert approval_gate(approval, approver, START, "different") == "action_hash_mismatch"
    assert approval_gate(approval, approver, START + timedelta(minutes=5), "h") == (
        "approval_expired"
    )


def test_provider_is_idempotent_and_requires_a_fenced_transaction() -> None:
    clock = VirtualClock(START)
    device = DeviceSnapshot(
        device_id=UUID(int=90),
        device_type=DeviceType.WATER_SHUTOFF_VALVE,
        status="active",
        zone_ids=frozenset({"basement"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
    )
    provider = SimulatorActionProvider(clock)
    provider.register_device(device)
    action = CloseValveAction(device.device_id, UUID(int=91))
    with pytest.raises(DefinitiveAdapterError, match="fenced_tx_unavailable"):
        asyncio.run(provider.execute(action, "mission:task:0", fenced_tx_factory=None))

    entered: list[bool] = []

    @contextmanager
    def fenced_tx() -> Iterator[object]:
        entered.append(True)
        yield object()

    receipt = asyncio.run(provider.execute(action, "mission:task:0", fenced_tx_factory=fenced_tx))
    replay = asyncio.run(provider.execute(action, "mission:task:0", fenced_tx_factory=fenced_tx))
    assert receipt == replay
    assert receipt.simulated is True
    assert receipt.receipt_id == uuid5(ZOGO_HOME_NAMESPACE, "mission:task:0")
    assert provider.call_count == 1
    assert provider.read_state(device.device_id) == "closed"
    assert entered == [True]


def test_provider_rolls_back_simulated_state_if_fenced_transaction_fails() -> None:
    device = DeviceSnapshot(
        device_id=UUID(int=92),
        device_type=DeviceType.GAS_SHUTOFF_VALVE,
        status="active",
        zone_ids=frozenset({"utility"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
    )
    provider = SimulatorActionProvider(VirtualClock(START))
    provider.register_device(device)

    @contextmanager
    def failed_tx() -> Iterator[object]:
        yield object()
        raise RuntimeError("commit_failed")

    with pytest.raises(RuntimeError, match="commit_failed"):
        asyncio.run(
            provider.execute(
                CloseValveAction(device.device_id, UUID(int=93)),
                "mission:task:1",
                fenced_tx_factory=failed_tx,
            )
        )
    assert provider.read_state(device.device_id) == "open"


def test_readback_uses_post_action_fresh_simulated_samples_only() -> None:
    applied_at = START
    flow = [
        _reading(SensorType.FLOW_RATE, 0, START + timedelta(seconds=second), sensor_ref="flow")
        for second in (6, 7, 8)
    ]
    position = [
        _reading(
            SensorType.VALVE_POSITION,
            1,
            START + timedelta(seconds=second),
            sensor_ref="valve",
        )
        for second in (6, 7)
    ]
    results = verify_readback(
        flow + position,
        applied_at=applied_at,
        now=START + timedelta(seconds=10),
        flow_sensor="flow",
        valve_sensor="valve",
    )
    assert aggregate_verification(results) == "verified_contained"
    stale = verify_readback(
        flow,
        applied_at=None,
        now=START + timedelta(seconds=10),
        flow_sensor="flow",
        valve_sensor="valve",
    )
    assert aggregate_verification(stale) == "needs_attention"


def test_reading_values_must_match_catalog_range() -> None:
    raw = ReadingIn(
        event_id=UUID(int=100),
        sensor_id=UUID(int=101),
        observed_at="2025-01-01T00:00:00Z",
        value=Decimal("101"),
        unit="pct_lel",
        quality=Quality.GOOD,
        source=ReadingSource.SIMULATOR,
        simulated=True,
    )
    assert validate_reading(raw, SensorType.GAS_LEL) == "value_out_of_range"


def test_water_leak_golden_stream_matches_fixture() -> None:
    scenario = load_scenario(SCENARIO_ROOT / "water_leak_basement_v1.json")
    stream = generate_stream(
        scenario,
        7,
        FailureMode.NONE,
        UUID(int=44),
        START,
        0,
        60,
    )
    fixture = (
        SCENARIO_ROOT.parents[3]
        / "tests"
        / "fixtures"
        / "home"
        / "golden"
        / "water_leak_basement_v1.json"
    )
    assert canonical_stream_json(stream) == fixture.read_bytes().strip()
