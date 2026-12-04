"""Typed ZOGO Home settings with fail-closed cross-field validation."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator


class HomeSettings(BaseModel):
    model_config = {"extra": "forbid", "frozen": True}

    action_provider: Literal["simulator"] = "simulator"
    accept_real_readings: bool = False
    max_body_bytes: Annotated[int, Field(ge=1024, le=1048576)] = 65536
    max_batch_readings: Annotated[int, Field(ge=1, le=100)] = 100
    max_backfill_seconds: Annotated[int, Field(ge=60, le=604800)] = 3600
    future_skew_tolerate_seconds: Annotated[int, Field(ge=0, le=3600)] = 5
    future_skew_reject_seconds: Annotated[int, Field(ge=1, le=86400)] = 30
    rate_sensor_per_minute: Annotated[int, Field(ge=1, le=100000)] = 120
    rate_household_per_minute: Annotated[int, Field(ge=1, le=100000)] = 600
    offline_factor: Annotated[int, Field(ge=2, le=10)] = 3
    incident_cooldown_seconds: Annotated[int, Field(ge=60, le=604800)] = 300
    sim_max_advance_seconds: Annotated[int, Field(ge=1, le=3600)] = 600
    verify_settle_seconds: Annotated[int, Field(ge=0, le=3600)] = 5
    verify_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 120
    verify_min_flow_readings: Annotated[int, Field(ge=1, le=100)] = 3
    verify_min_position_readings: Annotated[int, Field(ge=1, le=100)] = 2
    flow_stopped_max_l_per_min: Annotated[float, Field(ge=0, le=200)] = 0.5
    observe_max_polls: Annotated[int, Field(ge=1, le=120)] = 30
    sim_step_seconds: Annotated[int, Field(ge=1, le=3600)] = 5
    reading_retention_days: Annotated[int, Field(ge=1, le=365)] = 30
    model_profile: str = ""
    max_age_water_leak_seconds: Annotated[int, Field(ge=10, le=3600)] = 120
    max_age_flow_rate_seconds: Annotated[int, Field(ge=10, le=3600)] = 120
    max_age_gas_lel_seconds: Annotated[int, Field(ge=10, le=3600)] = 60
    max_age_gas_flow_seconds: Annotated[int, Field(ge=10, le=3600)] = 120
    max_age_smoke_obscuration_seconds: Annotated[int, Field(ge=10, le=3600)] = 60
    max_age_temperature_seconds: Annotated[int, Field(ge=10, le=3600)] = 300
    max_age_valve_position_seconds: Annotated[int, Field(ge=10, le=3600)] = 120

    @model_validator(mode="after")
    def cross_fields(self) -> HomeSettings:
        if self.future_skew_tolerate_seconds > self.future_skew_reject_seconds:
            raise ValueError("tolerate skew at most reject skew")
        if self.verify_settle_seconds >= self.verify_window_seconds:
            raise ValueError("settle seconds below window seconds")
        return self
