"""Strict, simulator-first Home data contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SensorType(StrEnum):
    WATER_LEAK = "water_leak"
    FLOW_RATE = "flow_rate"
    GAS_LEL = "gas_lel"
    GAS_FLOW = "gas_flow"
    SMOKE_OBSCURATION = "smoke_obscuration"
    TEMPERATURE = "temperature"
    VALVE_POSITION = "valve_position"


class DeviceType(StrEnum):
    WATER_SHUTOFF_VALVE = "water_shutoff_valve"
    GAS_SHUTOFF_VALVE = "gas_shutoff_valve"
    SENSOR_HUB = "sensor_hub"


class ZoneType(StrEnum):
    KITCHEN = "kitchen"
    BATHROOM = "bathroom"
    BASEMENT = "basement"
    UTILITY = "utility"
    LIVING = "living"
    BEDROOM = "bedroom"
    GARAGE = "garage"
    OTHER = "other"


class Quality(StrEnum):
    GOOD = "good"
    DEGRADED = "degraded"
    BAD = "bad"


class ReadingSource(StrEnum):
    SIMULATOR = "simulator"
    DEVICE_ADAPTER = "device_adapter"


class HazardType(StrEnum):
    WATER_LEAK = "water_leak"
    GAS_LEAK = "gas_leak"
    FIRE_SMOKE = "fire_smoke"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FailureMode(StrEnum):
    NONE = "none"
    VALVE_STUCK_OPEN = "valve_stuck_open"
    DEVICE_TIMEOUT = "device_timeout"
    PROVIDER_ERROR = "provider_error"


class ReadingIn(StrictModel):
    event_id: UUID
    sensor_id: UUID
    observed_at: str
    value: Decimal
    unit: Annotated[str, Field(min_length=1, max_length=16)]
    quality: Quality
    source: ReadingSource
    simulated: bool

    @field_validator("observed_at")
    @classmethod
    def validate_utc_z(cls, value: str) -> str:
        if not value.endswith("Z"):
            raise ValueError("observed_at_must_be_utc_z")
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        if parsed.utcoffset() != UTC.utcoffset(parsed):
            raise ValueError("observed_at_must_be_utc_z")
        return value

    @field_validator("value")
    @classmethod
    def finite_decimal(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("value_not_finite")
        return value

    @model_validator(mode="after")
    def source_flag_consistent(self) -> ReadingIn:
        expected = self.source is ReadingSource.SIMULATOR
        if self.simulated != expected:
            raise ValueError("simulated_flag_mismatch")
        return self

    def observed_datetime(self) -> datetime:
        return datetime.fromisoformat(self.observed_at[:-1] + "+00:00")


class HouseholdCreate(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    region_code: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class SimulationCreate(StrictModel):
    scenario_id: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
    seed: int
    failure_mode: FailureMode
    auto_advance: bool


class ZoneCreate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=60)]
    zone_type: ZoneType


class SensorCreate(StrictModel):
    zone_id: UUID
    device_id: UUID | None = None
    sensor_type: SensorType
    label: Annotated[str, Field(min_length=1, max_length=60)]


class DeviceCreate(StrictModel):
    device_type: DeviceType
    label: Annotated[str, Field(min_length=1, max_length=60)]
    note: Annotated[str, Field(max_length=200)] | None = None
    serves_zone_ids: Annotated[list[UUID], Field(min_length=1, max_length=10)]


class ContactCreate(StrictModel):
    display_name: Annotated[str, Field(min_length=1, max_length=40)]
    contact_role: Literal["occupant", "emergency_contact"]
    notify_channel: Literal["none", "in_app"]


class ScenarioStep(StrictModel):
    t_offset_seconds: Annotated[int, Field(ge=0)]
    sensor_ref: Annotated[str, Field(min_length=1, max_length=64)]
    sensor_type: SensorType
    value: Decimal
    unit: Annotated[str, Field(min_length=1, max_length=16)]
    noise_bound: Decimal = Decimal("0")
    annotation: str | None = None


class Scenario(StrictModel):
    scenario_id: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
    scenario_version: Literal[1]
    household_template: dict[str, object]
    steps: list[ScenarioStep]


class SensorReading(StrictModel):
    """Persisted/derived Reading shape; all simulator outputs remain visibly marked."""

    event_id: UUID
    sensor_id: UUID
    sensor_ref: str
    sensor_type: SensorType
    observed_at: datetime
    value: Decimal
    unit: str
    quality: Quality = Quality.GOOD
    source: ReadingSource = ReadingSource.SIMULATOR
    simulated: Literal[True] = True
    checksum: str
    received_at: datetime | None = None
    effective_at: datetime | None = None
    correlation_id: str | None = None
    clock_skew_adjusted: bool = False
    out_of_order: bool = False

    @field_validator("observed_at")
    @classmethod
    def normalize_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamp_must_be_timezone_aware")
        return value.astimezone(UTC)

    @field_validator("received_at", "effective_at")
    @classmethod
    def normalize_optional_datetime(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("timestamp_must_be_timezone_aware")
        return None if value is None else value.astimezone(UTC)


class Hypothesis(StrictModel):
    hypothesis_code: Literal[
        "hazard_likely", "benign_likely", "sensor_fault_likely", "inconclusive"
    ]
    explanation: Annotated[str, Field(min_length=1, max_length=800)]
    evidence_ids: Annotated[list[UUID], Field(min_length=1, max_length=20)]


class HomeInvestigationInput(StrictModel):
    incident_id: UUID
    as_of: datetime


class HomeInvestigationOutput(StrictModel):
    summary: Annotated[str, Field(min_length=1, max_length=1000)]
    hypotheses: Annotated[list[Hypothesis], Field(max_length=5)]
    recommended_next_step: Literal[
        "monitor", "request_containment_review", "dismiss_review", "check_sensor"
    ]
    uncertainties: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=10)]


class RuleSignal(StrictModel):
    rule_id: str
    sensor_ref: str
    role: Literal["trigger", "corroboration", "conflict"]
    event_ids: tuple[UUID, ...]
    severity: Severity


class IncidentDraft(StrictModel):
    hazard_type: HazardType
    severity: Severity
    zone_id: str
    assessment_basis: Literal["deterministic", "ambiguous"]
    ambiguity_codes: tuple[str, ...] = ()
    signal_rule_ids: tuple[str, ...]
    simulated: Literal[True] = True
