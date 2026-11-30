"""Strict Reading validation, canonical form and provenance checksum."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final
from typing import Literal

from .models import Quality, ReadingIn, SensorType


@dataclass(frozen=True)
class SensorCatalogEntry:
    unit: str
    minimum: Decimal
    maximum: Decimal
    max_age_seconds: int


SENSOR_CATALOG: Final[dict[SensorType, SensorCatalogEntry]] = {
    SensorType.WATER_LEAK: SensorCatalogEntry("bool", Decimal(0), Decimal(1), 120),
    SensorType.FLOW_RATE: SensorCatalogEntry("l_per_min", Decimal(0), Decimal(200), 120),
    SensorType.GAS_LEL: SensorCatalogEntry("pct_lel", Decimal(0), Decimal(100), 60),
    SensorType.GAS_FLOW: SensorCatalogEntry("l_per_min", Decimal(0), Decimal(500), 120),
    SensorType.SMOKE_OBSCURATION: SensorCatalogEntry("pct_per_m", Decimal(0), Decimal(100), 60),
    SensorType.TEMPERATURE: SensorCatalogEntry("celsius", Decimal(-40), Decimal(150), 300),
    SensorType.VALVE_POSITION: SensorCatalogEntry("bool", Decimal(0), Decimal(1), 120),
}


def validate_reading(reading: ReadingIn, sensor_type: SensorType) -> str | None:
    """Return a stable per-entry error code, or ``None`` for a valid Reading."""
    catalog = SENSOR_CATALOG[sensor_type]
    if reading.unit != catalog.unit:
        return "unit_mismatch"
    if not reading.value.is_finite():
        return "value_not_finite"
    if reading.value < catalog.minimum or reading.value > catalog.maximum:
        return "value_out_of_range"
    if catalog.unit == "bool" and reading.value not in (Decimal(0), Decimal(1)):
        return "value_out_of_range"
    return None


def _utc_z(value: str) -> str:
    if not value.endswith("Z"):
        raise ValueError("observed_at_must_be_utc_z")
    return value


def canonical_form(reading: ReadingIn) -> bytes:
    """Canonical JSON for the eight checksum fields; numeric values are fixed-scale strings."""
    document = {
        "event_id": str(reading.event_id),
        "sensor_id": str(reading.sensor_id),
        "observed_at": _utc_z(reading.observed_at),
        "value": format(reading.value.quantize(Decimal("0.0001")), ".4f"),
        "unit": reading.unit,
        "quality": reading.quality.value,
        "source": reading.source.value,
        "simulated": reading.simulated,
    }
    return json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def checksum(reading: ReadingIn) -> str:
    return hashlib.sha256(canonical_form(reading)).hexdigest()


def confidence(quality: Quality) -> Decimal:
    return {
        Quality.GOOD: Decimal("1.00"),
        Quality.DEGRADED: Decimal("0.60"),
        Quality.BAD: Decimal("0.00"),
    }[quality]


@dataclass(frozen=True)
class EffectiveTime:
    effective_at: datetime
    clock_skew_adjusted: bool
    out_of_order: bool = False


def effective_at(
    observed_at: datetime,
    now: datetime,
    *,
    max_backfill_seconds: int = 3600,
    tolerate_skew_seconds: int = 5,
    reject_skew_seconds: int = 30,
) -> EffectiveTime:
    """Deterministic effective-time decision shared by API and simulator ingestion."""
    if observed_at < now - timedelta(seconds=max_backfill_seconds):
        raise ValueError("reading_too_old")
    if observed_at > now + timedelta(seconds=reject_skew_seconds):
        raise ValueError("reading_in_future")
    if observed_at > now + timedelta(seconds=tolerate_skew_seconds):
        return EffectiveTime(now, True)
    return EffectiveTime(observed_at, False)


def age_seconds(last_seen_at: datetime | None, now: datetime) -> int | None:
    if last_seen_at is None:
        return None
    age = max(0.0, (now - last_seen_at).total_seconds())
    return int(age)


def freshness_state(
    last_seen_at: datetime | None,
    now: datetime,
    max_age: int,
    offline_factor: int = 3,
) -> Literal["fresh", "stale", "offline"]:
    age = age_seconds(last_seen_at, now)
    if age is None or age > offline_factor * max_age:
        return "offline"
    if age <= max_age:
        return "fresh"
    return "stale"


def is_current(observed_at: datetime, now: datetime, max_age: int) -> bool:
    age = max(0.0, (now - observed_at).total_seconds())
    return age <= max_age


def device_online(
    *,
    device_type: str,
    valve_position_freshness: Literal["fresh", "stale", "offline"] | None = None,
    sensor_freshness: tuple[Literal["fresh", "stale", "offline"], ...] = (),
) -> bool:
    if device_type == "sensor_hub":
        return "fresh" in sensor_freshness
    return valve_position_freshness == "fresh"


def confidence_for_readings(readings: list[object]) -> Decimal:
    if not readings:
        return Decimal("0.00")
    qualities = [
        getattr(reading, "quality", None)
        for reading in readings
        if getattr(reading, "quality", None) is not None
    ]
    if not qualities:
        return Decimal("0.00")
    if any(quality == Quality.BAD or quality == "bad" for quality in qualities):
        return Decimal("0.00")
    if any(quality == Quality.DEGRADED or quality == "degraded" for quality in qualities):
        return Decimal("0.60")
    return Decimal("1.00")


def sliding_window_limiter(
    timestamps: list[datetime],
    now: datetime,
    *,
    limit: int,
    window_seconds: int = 60,
) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds) for a pure in-memory timestamp window."""
    cutoff = now - timedelta(seconds=window_seconds)
    recent = [timestamp for timestamp in timestamps if timestamp >= cutoff]
    if len(recent) < limit:
        return True, 0
    oldest = min(recent)
    retry = max(1, min(60, int((oldest + timedelta(seconds=window_seconds) - now).total_seconds())))
    return False, retry
