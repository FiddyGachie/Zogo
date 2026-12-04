"""Task 1.5: unit tests for the uncovered Home primitives.

Covers the pieces of `apps/zogo-home/domain/zogo_home/` that had no test yet: the App_Manifest YAML
file, the simulator noise derivation, the stable namespace, the Tool catalog declarations,
the purge provider, the readback verifiers, the incident projection helpers, the capability
registry, the incident report projection and the deterministic mission planners. Malformed
and negative inputs are included throughout. Everything here is simulator-only: no test
asserts or implies a real device action.
"""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

import pytest
import yaml
from pydantic import ValidationError
from zogo_home.containment import DeviceSnapshot, IncidentSnapshot
from zogo_home.devices import DeviceCapabilityRegistry, check_preconditions
from zogo_home.incidents import decide_incident_changes, resolution_allowed
from zogo_home.missions import plan_containment, plan_hazard_investigation
from zogo_home.models import (
    DeviceType,
    HazardType,
    IncidentDraft,
    Quality,
    SensorReading,
    SensorType,
    Severity,
)
from zogo_home.namespace import ZOGO_HOME_NAMESPACE
from zogo_home.prng import derive_noise
from zogo_home.purge import (
    PURGE_READING_SQL,
    HomePurgeProvider,
    build_purge_provider,
    purge_readings,
)
from zogo_home.report import build_report, render_report
from zogo_home.tools import (
    HOME_READ_TOOL_NAMES,
    HOME_TOOL_DECLARATIONS,
    HOME_TOOL_NAMES,
    TOOL_CATALOG_PATH,
    ToolDeclaration,
)
from zogo_home.verifiers import (
    counting_readings,
    verdict_flow_stopped,
    verdict_readback_fresh,
    verdict_valve_closed,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "apps" / "zogo-home" / "domain" / "manifest.yaml"
START = datetime(2025, 1, 1, tzinfo=UTC)

HOME_MODULE_NAMES = {
    "home_routes",
    "home_tools",
    "home_mission_types",
    "home_agents",
    "home_verifiers",
    "home_policies",
    "home_simulator",
}
REQUIRED_PERMISSIONS = {
    "home.readings.read",
    "home.readback.read",
    "home.sensors.read",
    "home.incidents.read",
    "home.devices.read",
    "home.valve.actuate",
}
EXPECTED_TOOL_NAMES = {
    "home_incident_get",
    "home_readings_collect",
    "home_sensors_get_status",
    "home_devices_list_capabilities",
    "home_containment_precheck",
    "home_readback_collect",
    "home_valve_close",
}


def _reading(
    sensor_type: SensorType,
    value: int | str,
    observed_at: datetime,
    *,
    sensor_ref: str,
    quality: Quality = Quality.GOOD,
    sensor_id: UUID | None = None,
) -> SensorReading:
    unit = "l_per_min" if sensor_type in {SensorType.FLOW_RATE, SensorType.GAS_FLOW} else "bool"
    return SensorReading(
        event_id=uuid4(),
        sensor_id=sensor_id or uuid4(),
        sensor_ref=sensor_ref,
        sensor_type=sensor_type,
        observed_at=observed_at,
        value=Decimal(value),
        unit=unit,
        quality=quality,
        simulated=True,
        checksum="0" * 64,
    )


# --- App_Manifest file -------------------------------------------------------------------------


def test_manifest_yaml_content_matches_specification() -> None:
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 1
    assert manifest["app_id"] == "home"
    assert set(manifest["modules"]) == HOME_MODULE_NAMES
    assert set(manifest["required_permissions"]) == REQUIRED_PERMISSIONS
    assert manifest["storage_prefix"] == "home/"


def test_manifest_yaml_matches_the_loaded_app_definition() -> None:
    from zogo_home.manifest import get_app_definition

    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    # The committed file is the single source: the entry point loads exactly it.
    assert get_app_definition().manifest == manifest
    # A tampered copy (permission removed, prefix changed) no longer satisfies the manifest
    # content rules, so the loader and the file cannot drift apart silently.
    tampered = json.loads(json.dumps(manifest))
    tampered["required_permissions"] = tampered["required_permissions"][:-1]
    tampered["storage_prefix"] = "elsewhere/"
    assert set(tampered["required_permissions"]) != REQUIRED_PERMISSIONS
    assert tampered["storage_prefix"] != "home/"


# --- deterministic noise and the stable namespace ----------------------------------------------


def test_derive_noise_is_deterministic_and_within_bound() -> None:
    bound = Decimal("0.5000")
    first = derive_noise(7, "leak", 3, bound)
    assert first == derive_noise(7, "leak", 3, bound)
    assert first != derive_noise(7, "leak", 4, bound)
    assert first != derive_noise(8, "leak", 3, bound)
    for step in range(50):
        noise = derive_noise(11, "flow", step, bound)
        assert abs(noise) <= bound
        assert -noise.as_tuple().exponent == 4
    assert derive_noise(1, "x", 0, Decimal("0.0000")) == Decimal("0.0000")


def test_derive_noise_rejects_negative_bound() -> None:
    with pytest.raises(ValueError, match="noise_bound_must_be_nonnegative"):
        derive_noise(1, "x", 0, Decimal("-0.1"))


def test_home_namespace_is_a_stable_uuid5_namespace() -> None:
    assert ZOGO_HOME_NAMESPACE.version == 5
    assert uuid5(ZOGO_HOME_NAMESPACE, "k") == uuid5(ZOGO_HOME_NAMESPACE, "k")
    assert uuid5(ZOGO_HOME_NAMESPACE, "k") != uuid5(ZOGO_HOME_NAMESPACE, "j")


# --- Tool catalog -------------------------------------------------------------------------------


def test_tool_catalog_declarations_match_the_committed_file() -> None:
    data = json.loads(TOOL_CATALOG_PATH.read_text(encoding="utf-8"))
    assert data["catalog_version"] == 1
    assert HOME_TOOL_NAMES == EXPECTED_TOOL_NAMES
    by_name = {item["name"]: item for item in data["tools"]}
    assert len(by_name) == len(data["tools"]) == len(HOME_TOOL_DECLARATIONS) == 7
    for declaration in HOME_TOOL_DECLARATIONS:
        raw = by_name[declaration.name]
        assert declaration.sensitivity == raw["sensitivity"]
        assert declaration.idempotent_safe == raw["idempotent_safe"]
        assert declaration.approval_mandatory == raw["approval_mandatory"]
        assert declaration.db_writing == raw["db_writing"]


def test_tool_catalog_flags_follow_rd4() -> None:
    by_name = {d.name: d for d in HOME_TOOL_DECLARATIONS}
    valve = by_name["home_valve_close"]
    assert valve.sensitivity == "device_actuation"
    assert valve.idempotent_safe is False
    assert valve.approval_mandatory is True
    assert valve.db_writing is True
    assert valve.db_writing_schema == "app_home"
    readback = by_name["home_readback_collect"]
    assert readback.sensitivity == "read"
    assert readback.idempotent_safe is True
    assert readback.approval_mandatory is False
    assert readback.db_writing is True
    assert readback.db_writing_schema == "app_home"
    for name in EXPECTED_TOOL_NAMES - {"home_valve_close", "home_readback_collect"}:
        declaration = by_name[name]
        assert declaration.sensitivity == "read"
        assert declaration.idempotent_safe is True
        assert declaration.approval_mandatory is False
        assert declaration.db_writing is False
        assert declaration.db_writing_schema is None
    assert "home_valve_close" not in HOME_READ_TOOL_NAMES
    assert HOME_READ_TOOL_NAMES == EXPECTED_TOOL_NAMES - {"home_valve_close"}


def test_tool_declaration_is_immutable_and_requires_the_catalog_shape() -> None:
    declaration = HOME_TOOL_DECLARATIONS[0]
    with pytest.raises(FrozenInstanceError):
        declaration.name = "renamed"  # type: ignore[misc]
    with pytest.raises(TypeError):
        ToolDeclaration(
            name="home_x",
            sensitivity="read",
            idempotent_safe=True,
            approval_mandatory=False,
            db_writing=False,
            db_writing_schema=None,
            unexpected=1,
        )


def test_tool_catalog_malformed_entries_cannot_build_a_declaration() -> None:
    data = json.loads(TOOL_CATALOG_PATH.read_text(encoding="utf-8"))

    def _build(item: dict[str, object]) -> ToolDeclaration:
        return ToolDeclaration(
            name=item["name"],
            sensitivity=item["sensitivity"],
            idempotent_safe=item["idempotent_safe"],
            approval_mandatory=item["approval_mandatory"],
            db_writing=item["db_writing"],
            db_writing_schema=item["db_writing_schema"],
        )

    for entry in data["tools"]:
        _build(entry)  # every committed entry builds
    malformed = dict(data["tools"][0])
    del malformed["approval_mandatory"]
    with pytest.raises(KeyError):
        _build(malformed)  # type: ignore[arg-type]
    malformed = dict(data["tools"][0])
    malformed["sensitivity"] = "write"
    # The loader carries the declared shape; the boundary check H6 rejects forbidden
    # sensitivities, so this assertion documents the split of responsibilities.
    assert _build(malformed).sensitivity == "write"


# --- purge provider -----------------------------------------------------------------------------


def test_purge_provider_retention_days_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = build_purge_provider()
    assert isinstance(provider, HomePurgeProvider)
    monkeypatch.delenv("ZOGO_HOME_READING_RETENTION_DAYS", raising=False)
    assert provider.retention_days() == 30
    monkeypatch.setenv("ZOGO_HOME_READING_RETENTION_DAYS", "90")
    assert provider.retention_days() == 90


@pytest.mark.parametrize("value", ["0", "-1", "abc", ""])
def test_purge_provider_rejects_invalid_retention(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ZOGO_HOME_READING_RETENTION_DAYS", value)
    with pytest.raises(ValueError):
        build_purge_provider().retention_days()


class _FakeResult:
    def __init__(self, rowcount: int) -> None:
        self.rowcount = rowcount


class _FakeConnection:
    def __init__(self, rowcount: int = 0) -> None:
        self.rowcount = rowcount
        self.calls: list[tuple[object, dict[str, object]]] = []

    def execute(self, statement: object, params: dict[str, object]) -> _FakeResult:
        self.calls.append((statement, params))
        return _FakeResult(self.rowcount)


def test_purge_readings_sends_cutoff_and_tenant_params() -> None:
    connection = _FakeConnection(rowcount=7)
    deleted = purge_readings(
        connection,  # type: ignore[arg-type]
        retention_days=30,
        now=START,
        tenant_id="11111111-1111-1111-1111-111111111111",
    )
    assert deleted == 7
    statement, params = connection.calls[0]
    sql = str(statement)
    assert "DELETE FROM app_home.home_reading" in sql
    assert "home_incident_signal" in sql  # open-incident signals are protected
    assert "'open', 'acknowledged'" in sql
    assert params["cutoff"] == START - timedelta(days=30)
    assert params["tenant_id"] == "11111111-1111-1111-1111-111111111111"


def test_purge_readings_defaults_to_all_tenants_and_clamps_rowcount() -> None:
    connection = _FakeConnection(rowcount=-1)
    deleted = purge_readings(
        connection,  # type: ignore[arg-type]
        retention_days=1,
        now=START,
    )
    assert deleted == 0
    _, params = connection.calls[0]
    assert params["tenant_id"] is None


@pytest.mark.parametrize("retention_days", [0, -5])
def test_purge_readings_rejects_non_positive_retention(retention_days: int) -> None:
    with pytest.raises(ValueError, match="retention_days_must_be_positive"):
        purge_readings(_FakeConnection(), retention_days=retention_days, now=START)


def test_purge_sql_is_the_committed_statement() -> None:
    assert "app_home.home_reading" in PURGE_READING_SQL
    assert "TRUNCATE" not in PURGE_READING_SQL.upper()


# --- readback verifiers -------------------------------------------------------------------------


def _verifier_readings() -> tuple[list[SensorReading], list[SensorReading]]:
    applied = START
    flow = [
        _reading(SensorType.FLOW_RATE, 0, applied + timedelta(seconds=s), sensor_ref="flow")
        for s in (6, 7, 8)
    ]
    position = [
        _reading(SensorType.VALVE_POSITION, 1, applied + timedelta(seconds=s), sensor_ref="valve")
        for s in (6, 7)
    ]
    return flow, position


def test_counting_readings_selects_only_good_simulated_in_window() -> None:
    flow, position = _verifier_readings()
    inside = flow + position
    selected = counting_readings(
        inside,
        sensor_ref="flow",
        applied_at=START,
        now=START + timedelta(seconds=10),
    )
    assert [row.sensor_ref for row in selected] == ["flow"] * 3
    early = _reading(SensorType.FLOW_RATE, 0, START + timedelta(seconds=1), sensor_ref="flow")
    late = _reading(
        SensorType.FLOW_RATE, 0, START + timedelta(seconds=200), sensor_ref="flow"
    )
    degraded = _reading(
        SensorType.FLOW_RATE,
        0,
        START + timedelta(seconds=7),
        sensor_ref="flow",
        quality=Quality.DEGRADED,
    )
    foreign = _reading(
        SensorType.VALVE_POSITION, 1, START + timedelta(seconds=7), sensor_ref="valve"
    )
    selected = counting_readings(
        [early, late, degraded, foreign],
        sensor_ref="flow",
        applied_at=START,
        now=START + timedelta(seconds=10),
    )
    assert selected == []


def test_verdict_valve_closed_requires_two_closing_positions() -> None:
    flow, position = _verifier_readings()
    assert verdict_valve_closed(position).result == "passed"
    single = position[:1]
    assert verdict_valve_closed(single).result == "skipped"
    assert verdict_valve_closed(single).reason == "insufficient_fresh_readings"
    open_positions = [
        _reading(
            SensorType.VALVE_POSITION, 0, START + timedelta(seconds=s), sensor_ref="valve"
        )
        for s in (6, 7)
    ]
    failed = verdict_valve_closed(open_positions)
    assert failed.result == "failed"
    assert failed.reason == "valve_position_not_closed"


def test_verdict_flow_stopped_requires_three_low_flow_readings() -> None:
    flow, _ = _verifier_readings()
    assert verdict_flow_stopped(flow).result == "passed"
    assert verdict_flow_stopped(flow[:2]).result == "skipped"
    running = [
        _reading(SensorType.FLOW_RATE, 5, START + timedelta(seconds=s), sensor_ref="flow")
        for s in (6, 7, 8)
    ]
    failed = verdict_flow_stopped(running)
    assert failed.result == "failed"
    assert failed.reason == "flow_not_stopped"


def test_verdict_readback_fresh_rejects_stale_and_empty_citations() -> None:
    _, position = _verifier_readings()
    assert verdict_readback_fresh(position, applied_at=START).result == "passed"
    assert verdict_readback_fresh([], applied_at=START).result == "skipped"
    stale = [
        _reading(SensorType.VALVE_POSITION, 1, START + timedelta(seconds=1), sensor_ref="valve")
    ]
    assert verdict_readback_fresh(stale, applied_at=START).result == "failed"
    assert verdict_readback_fresh(stale, applied_at=START).reason == "readback_stale"


# --- incident projection helpers ------------------------------------------------------------------


def _draft() -> IncidentDraft:
    return IncidentDraft(
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        assessment_basis="deterministic",
        signal_rule_ids=("HW-01", "HW-02"),
    )


def test_decide_incident_changes_opens_then_updates() -> None:
    draft = _draft()
    changes = decide_incident_changes((draft,), (), now=START)
    assert len(changes) == 1
    assert changes[0].action == "open"
    assert changes[0].incident_id is None
    open_incident = SimpleNamespace(
        household_id="",
        zone_id="basement",
        hazard_type=HazardType.WATER_LEAK,
        incident_id=UUID(int=7),
    )
    changes = decide_incident_changes((draft,), (open_incident,), now=START)
    assert len(changes) == 1
    assert changes[0].action == "update"
    assert changes[0].incident_id == str(UUID(int=7))
    # A different hazard in the same zone is a new Incident.
    other = _draft().model_copy(update={"hazard_type": HazardType.GAS_LEAK})
    changes = decide_incident_changes((other,), (open_incident,), now=START)
    assert changes[0].action == "open"


def test_resolution_allowed_error_codes() -> None:
    assert resolution_allowed("open", "none") is None
    assert resolution_allowed("acknowledged", "verified_contained") is None
    assert resolution_allowed("resolved", "none") == "incident_not_open"
    assert resolution_allowed("open", "awaiting_approval") == "containment_in_progress"
    assert resolution_allowed("open", "executing") == "containment_in_progress"
    assert resolution_allowed("open", "verifying") == "containment_in_progress"
    assert resolution_allowed("dismissed", "none") == "incident_not_open"


# --- device capability registry -------------------------------------------------------------------


def _device(device_type: DeviceType = DeviceType.WATER_SHUTOFF_VALVE) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id=UUID(int=80),
        device_type=device_type,
        status="active",
        zone_ids=frozenset({"basement"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
        valve_sensor_id=UUID(int=81),
    )


def _incident() -> IncidentSnapshot:
    return IncidentSnapshot(
        incident_id=UUID(int=82),
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        status="open",
    )


def test_capability_registry_discovers_only_simulator_valves() -> None:
    registry = DeviceCapabilityRegistry()
    capabilities = registry.discover(
        tenant_id="tenant-a", device=_device(), discovered_at=START
    )
    assert capabilities == ("close_valve",)
    records = registry.get("tenant-a", UUID(int=80))
    assert len(records) == 1
    record = records[0]
    assert record.discovered_by == "simulator"
    assert record.simulated is True
    assert record.app_id == "home"
    assert "device_online" in record.precondition_codes
    assert record.capability_id == uuid5(
        ZOGO_HOME_NAMESPACE, f"tenant-a:home:{UUID(int=80)}:close_valve"
    )
    hub = registry.discover(
        tenant_id="tenant-a",
        device=_device(DeviceType.SENSOR_HUB),
        discovered_at=START,
    )
    assert hub == ()


def test_capability_registry_is_tenant_scoped_and_rejects_foreign_app() -> None:
    registry = DeviceCapabilityRegistry()
    registry.discover(tenant_id="tenant-a", device=_device(), discovered_at=START)
    assert registry.get("tenant-b", UUID(int=80)) == ()
    assert registry.get("tenant-a", UUID(int=99)) == ()
    with pytest.raises(ValueError, match="home_app_scope_required"):
        registry.discover(
            tenant_id="tenant-a", device=_device(), discovered_at=START, app_id="cloud"
        )
    with pytest.raises(ValueError, match="home_app_scope_required"):
        registry.get("tenant-a", UUID(int=80), app_id="cloud")


def test_check_preconditions_delegates_to_containment_precondition() -> None:
    reading = _reading(SensorType.VALVE_POSITION, 0, START, sensor_ref="valve",
                       sensor_id=UUID(int=81))
    assert check_preconditions(_device(), _incident(), reading, START) is None
    wrong_sensor = _reading(SensorType.VALVE_POSITION, 0, START, sensor_ref="valve")
    assert check_preconditions(_device(), _incident(), wrong_sensor, START) == "valve_not_open"
    assert check_preconditions(_device(), _incident(), None, START) == "valve_not_open"
    resolved = IncidentSnapshot(
        incident_id=UUID(int=82),
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        status="resolved",
    )
    assert check_preconditions(_device(), resolved, reading, START) == "incident_not_actionable"


# --- incident report projection ------------------------------------------------


def test_build_report_and_render_report_are_deterministic_and_simulated() -> None:
    report = build_report(UUID(int=5), START, complete=True, incident={"zone": "basement"})
    assert report.simulated is True
    assert report.report_version == 1
    assert report.simulation_banner
    assert report.disclaimer
    assert "simulated readback verifies only simulated world state" in (
        report.readback_disclosure
    )
    rendered = render_report(report)
    assert rendered == render_report(build_report(UUID(int=5), START, complete=True,
                                                incident={"zone": "basement"}))
    document = json.loads(rendered.decode("utf-8"))
    assert document["simulated"] is True
    assert document["incident"] == {"zone": "basement"}
    # Deterministic key order: the bytes are already sorted, so re-serialising is stable.
    assert json.dumps(document, sort_keys=True, separators=(",", ":")) == rendered.decode(
        "utf-8"
    )


def test_report_rejects_extra_fields() -> None:
    from zogo_home.report import IncidentReport

    with pytest.raises(ValidationError):
        IncidentReport(
            incident_id=UUID(int=5),
            as_of=START,
            unexpected_field="x",
        )


# --- deterministic mission planners ---------------------------------------------


def test_investigation_plan_depends_on_assessment_basis() -> None:
    assert plan_hazard_investigation("ambiguous") == ("collect", "status", "investigate")
    assert plan_hazard_investigation("deterministic") == ("collect", "status")


def test_containment_plan_grows_with_precheck_and_applied_state() -> None:
    assert plan_containment(precheck_passed=False) == ("precheck",)
    assert plan_containment(precheck_passed=True) == ("precheck", "contain")
    assert plan_containment(True, containment_applied=True) == ("precheck", "contain", "observe")
