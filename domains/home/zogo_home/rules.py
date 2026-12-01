"""Versioned deterministic threshold and correlation rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from .models import HazardType, IncidentDraft, Quality, SensorReading, SensorType, Severity
from .readings import SENSOR_CATALOG

CATALOG_VERSION = "home-rules-v1"


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    sensor_type: SensorType
    trigger_value: Decimal
    trigger_count: int
    trigger_span_seconds: int
    clear_value: Decimal
    clear_count: int
    clear_span_seconds: int
    severity: Severity


RULES = (
    RuleSpec("HW-01", SensorType.WATER_LEAK, Decimal(1), 2, 10, Decimal(1), 3, 60, Severity.MEDIUM),
    RuleSpec("HW-02", SensorType.FLOW_RATE, Decimal(6), 3, 60, Decimal(1), 3, 60, Severity.LOW),
    RuleSpec("HG-01", SensorType.GAS_LEL, Decimal(10), 2, 10, Decimal(5), 3, 60, Severity.HIGH),
    RuleSpec(
        "HG-02", SensorType.GAS_LEL, Decimal(20), 2, 10, Decimal(10), 3, 60, Severity.CRITICAL
    ),
    RuleSpec(
        "HS-01",
        SensorType.SMOKE_OBSCURATION,
        Decimal(4),
        2,
        10,
        Decimal(2),
        3,
        60,
        Severity.MEDIUM,
    ),
    RuleSpec(
        "HS-02",
        SensorType.TEMPERATURE,
        Decimal(40),
        1,
        0,
        Decimal(35),
        3,
        60,
        Severity.MEDIUM,
    ),
)


@dataclass(frozen=True)
class RuleState:
    rule_id: str
    sensor_ref: str
    active: bool
    since: datetime | None


@dataclass(frozen=True)
class RuleOutcome:
    states: tuple[RuleState, ...]
    incidents: tuple[IncidentDraft, ...]


def correlate(
    active_rules: object,
    *,
    zone_id: str = "simulated-zone",
) -> tuple[IncidentDraft, ...]:
    """Pure HX-01 to HX-06 correlation from active rule identifiers or rule states."""
    if isinstance(active_rules, RuleOutcome):
        active = {state.rule_id for state in active_rules.states if state.active}
    elif isinstance(active_rules, (set, frozenset, tuple, list)):
        if active_rules and isinstance(next(iter(active_rules)), RuleState):
            active = {state.rule_id for state in active_rules if state.active}
        else:
            active = set(active_rules)
    else:
        active = set(getattr(active_rules, "active_rule_ids", ()) or ())

    incidents: list[IncidentDraft] = []
    if "HW-01" in active and "HW-02" in active:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.HIGH,
                zone_id=zone_id,
                assessment_basis="deterministic",
                signal_rule_ids=("HW-01", "HW-02"),
            )
        )
    elif "HW-01" in active:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.MEDIUM,
                zone_id=zone_id,
                assessment_basis="ambiguous",
                ambiguity_codes=("single_signal",),
                signal_rule_ids=("HW-01",),
            )
        )
    elif "HW-02" in active:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.LOW,
                zone_id=zone_id,
                assessment_basis="ambiguous",
                ambiguity_codes=("single_signal",),
                signal_rule_ids=("HW-02",),
            )
        )
    if "HG-02" in active:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.GAS_LEAK,
                severity=Severity.CRITICAL,
                zone_id=zone_id,
                assessment_basis="deterministic",
                signal_rule_ids=("HG-02",),
            )
        )
    elif "HG-01" in active:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.GAS_LEAK,
                severity=Severity.HIGH,
                zone_id=zone_id,
                assessment_basis="deterministic",
                signal_rule_ids=("HG-01",),
            )
        )
    if "HS-01" in active:
        if "HS-02" in active:
            incidents.append(
                IncidentDraft(
                    hazard_type=HazardType.FIRE_SMOKE,
                    severity=Severity.CRITICAL,
                    zone_id=zone_id,
                    assessment_basis="deterministic",
                    signal_rule_ids=("HS-01", "HS-02"),
                )
            )
        else:
            incidents.append(
                IncidentDraft(
                    hazard_type=HazardType.FIRE_SMOKE,
                    severity=Severity.MEDIUM,
                    zone_id=zone_id,
                    assessment_basis="ambiguous",
                    ambiguity_codes=("single_signal",),
                    signal_rule_ids=("HS-01",),
                )
            )
    return tuple(incidents)


def _is_current(reading: SensorReading, now: datetime) -> bool:
    effective_at = reading.effective_at or reading.observed_at
    age = max(0.0, (now - effective_at).total_seconds())
    return age <= SENSOR_CATALOG[reading.sensor_type].max_age_seconds


def _effective_at(reading: SensorReading) -> datetime:
    return reading.effective_at or reading.observed_at


def _series_satisfies(
    rows: list[SensorReading],
    *,
    count: int,
    span: int,
    predicate: object,
) -> bool:
    if len(rows) < count:
        return False
    selected = rows[-count:]
    test = predicate
    return (
        (_effective_at(selected[-1]) - _effective_at(selected[0])).total_seconds() >= span
        and all(test(row.value) for row in selected)  # type: ignore[operator]
    )


def evaluate_rules(
    readings: list[SensorReading],
    now: datetime,
    *,
    zone_id: str = "simulated-zone",
    previous_states: tuple[RuleState, ...] = (),
) -> RuleOutcome:
    ordered = sorted(readings, key=lambda row: (_effective_at(row), str(row.event_id)))
    state_map = {(state.rule_id, state.sensor_ref): state for state in previous_states}
    new_states: list[RuleState] = []
    triggered: dict[str, list[SensorReading]] = {}
    for rule in RULES:
        if rule.rule_id == "HS-02":
            continue
        sensors = sorted(
            {row.sensor_ref for row in ordered if row.sensor_type is rule.sensor_type}
            | {state.sensor_ref for state in previous_states if state.rule_id == rule.rule_id}
        )
        for sensor_ref in sensors:
            prior = state_map.get((rule.rule_id, sensor_ref))
            sequences: list[list[SensorReading]] = [[]]
            for row in ordered:
                if row.sensor_ref != sensor_ref or row.sensor_type is not rule.sensor_type:
                    continue
                if (
                    row.quality is not Quality.GOOD
                    or not row.simulated
                    or not _is_current(row, now)
                ):
                    if sequences[-1]:
                        sequences.append([])
                    continue
                sequences[-1].append(row)
            rows = sequences[-1]
            active = bool(prior and prior.active)
            trigger = _series_satisfies(
                rows,
                count=rule.trigger_count,
                span=rule.trigger_span_seconds,
                predicate=lambda value, threshold=rule.trigger_value: value >= threshold,
            )
            clear = _series_satisfies(
                rows,
                count=rule.clear_count,
                span=rule.clear_span_seconds,
                predicate=lambda value, threshold=rule.clear_value: value < threshold,
            )
            if active and clear:
                active = False
            elif not active and trigger:
                active = True
            completed = rows[-1] if rows else None
            since = (
                prior.since
                if prior and prior.active
                else (
                    _effective_at(completed)
                    if active and trigger and completed is not None
                    else None
                )
            )
            new_states.append(RuleState(rule.rule_id, sensor_ref, active, since))
            if active:
                triggered.setdefault(rule.rule_id, []).extend(rows[-rule.trigger_count :])

    # HS-02: temperature rise of at least 8 C over the lowest reading in 120 seconds.
    temperature_sensors = sorted(
        {row.sensor_ref for row in ordered if row.sensor_type is SensorType.TEMPERATURE}
        | {state.sensor_ref for state in previous_states if state.rule_id == "HS-02"}
    )
    for sensor_ref in temperature_sensors:
        prior = state_map.get(("HS-02", sensor_ref))
        active = bool(prior and prior.active)
        rows = [
            row
            for row in ordered
            if row.sensor_ref == sensor_ref
            and row.sensor_type is SensorType.TEMPERATURE
            and row.quality is Quality.GOOD
            and row.simulated
            and _is_current(row, now)
        ]
        trigger = False
        if rows:
            latest = rows[-1]
            latest_at = _effective_at(latest)
            window = [
                row
                for row in rows
                if latest_at - timedelta(seconds=120) <= _effective_at(row) <= latest_at
            ]
            if window:
                trigger = latest.value >= Decimal(40) and latest.value - min(
                    row.value for row in window
                ) >= Decimal(8)
        clear = _series_satisfies(
            rows,
            count=3,
            span=60,
            predicate=lambda value: value < Decimal(35),
        )
        if active and clear:
            active = False
        elif not active and trigger:
            active = True
        since = (
            prior.since
            if prior and prior.active
            else (_effective_at(rows[-1]) if active and rows else None)
        )
        new_states.append(RuleState("HS-02", sensor_ref, active, since))

    active_ids = {state.rule_id for state in new_states if state.active}
    incidents: list[IncidentDraft] = []
    fresh_good = [
        row
        for row in ordered
        if row.quality is Quality.GOOD and row.simulated and _is_current(row, now)
    ]
    water_leak = "HW-01" in active_ids
    water_flow = "HW-02" in active_ids
    if water_leak and water_flow:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.HIGH,
                zone_id=zone_id,
                assessment_basis="deterministic",
                signal_rule_ids=("HW-01", "HW-02"),
            )
        )
    elif water_leak:
        flow_readings = [row for row in fresh_good if row.sensor_type is SensorType.FLOW_RATE]
        ambiguity = (
            "conflicting_signals"
            if flow_readings and flow_readings[-1].value < 1
            else ("single_signal" if flow_readings else "correlated_sensor_stale")
        )
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.MEDIUM,
                zone_id=zone_id,
                assessment_basis="ambiguous",
                ambiguity_codes=(ambiguity,),
                signal_rule_ids=("HW-01",),
            )
        )
    elif water_flow:
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.WATER_LEAK,
                severity=Severity.LOW,
                zone_id=zone_id,
                assessment_basis="ambiguous",
                ambiguity_codes=("single_signal",),
                signal_rule_ids=("HW-02",),
            )
        )

    if "HG-01" in active_ids or "HG-02" in active_ids:
        severe = "HG-02" in active_ids
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.GAS_LEAK,
                severity=Severity.CRITICAL if severe else Severity.HIGH,
                zone_id=zone_id,
                assessment_basis="deterministic",
                signal_rule_ids=tuple(
                    rule_id for rule_id in ("HG-01", "HG-02") if rule_id in active_ids
                ),
            )
        )

    if "HS-01" in active_ids:
        corroborated = "HS-02" in active_ids
        incidents.append(
            IncidentDraft(
                hazard_type=HazardType.FIRE_SMOKE,
                severity=Severity.CRITICAL if corroborated else Severity.MEDIUM,
                zone_id=zone_id,
                assessment_basis="deterministic" if corroborated else "ambiguous",
                ambiguity_codes=() if corroborated else ("single_signal",),
                signal_rule_ids=("HS-01",) + (("HS-02",) if corroborated else ()),
            )
        )
    return RuleOutcome(tuple(new_states), tuple(incidents))
