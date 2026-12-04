"""Validated Home Reading ingestion shared by API and simulator callers."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from pydantic import ValidationError

from .models import ReadingIn, SensorReading, Severity
from .readings import SENSOR_CATALOG, checksum, effective_at, is_current, validate_reading
from .repositories import HomeState
from .rules import RULES, evaluate_rules


class RateLimitExceeded(ValueError):
    def __init__(self, retry_after: int) -> None:
        super().__init__("rate_limited")
        self.retry_after = retry_after


class IngestionService:
    """Apply per-entry validation and idempotency to one tenant/app-scoped state."""

    def ingest(
        self,
        batch: list[object],
        *,
        state: HomeState,
        now: datetime,
        correlation_id: str,
        origin: Literal["api", "simulator"] = "api",
        accept_real_readings: bool = False,
        max_backfill_seconds: int = 3600,
        tolerate_skew_seconds: int = 5,
        reject_skew_seconds: int = 30,
        rate_sensor_per_minute: int = 120,
        rate_household_per_minute: int = 600,
    ) -> dict[str, object]:
        parsed: list[tuple[ReadingIn | None, str | None]] = []
        valid_registered: list[tuple[ReadingIn, UUID]] = []

        for item in batch:
            try:
                reading = ReadingIn.model_validate(item)
            except ValidationError as error:
                code = (
                    "simulated_flag_mismatch"
                    if "simulated_flag_mismatch" in str(error)
                    else "reading_schema_invalid"
                )
                parsed.append((None, code))
                continue
            registration = state.sensors.get(reading.sensor_id)
            if registration is not None:
                valid_registered.append((reading, registration.household_id))
            parsed.append((reading, None))

        self._enforce_rate_limits(
            state,
            valid_registered,
            now,
            sensor_limit=rate_sensor_per_minute,
            household_limit=rate_household_per_minute,
        )

        results: list[dict[str, object]] = []
        incident_ids: list[str] = []
        accepted: list[SensorReading] = []
        for reading, schema_error in parsed:
            event_id = None if reading is None else reading.event_id
            if schema_error is not None:
                results.append(self._result(event_id, "rejected", schema_error))
                continue
            if reading is None:
                raise RuntimeError("reading missing after schema validation")
            sensor = state.sensors.get(reading.sensor_id)
            if sensor is None:
                results.append(self._result(reading.event_id, "rejected", "sensor_not_found"))
                continue
            if sensor.status != "active":
                results.append(self._result(reading.event_id, "rejected", "sensor_disabled"))
                continue
            if reading.source.value == "simulator" and not reading.simulated:
                results.append(
                    self._result(reading.event_id, "rejected", "simulated_flag_mismatch")
                )
                continue
            if reading.source.value == "device_adapter" and not accept_real_readings:
                results.append(
                    self._result(reading.event_id, "rejected", "real_readings_not_enabled")
                )
                continue
            if origin == "simulator" and reading.source.value != "simulator":
                results.append(
                    self._result(reading.event_id, "rejected", "simulated_flag_mismatch")
                )
                continue
            validation = validate_reading(reading, sensor.sensor_type)
            if validation is not None:
                results.append(self._result(reading.event_id, "rejected", validation))
                continue

            try:
                timing = effective_at(
                    reading.observed_datetime(),
                    now,
                    max_backfill_seconds=max_backfill_seconds,
                    tolerate_skew_seconds=tolerate_skew_seconds,
                    reject_skew_seconds=reject_skew_seconds,
                )
            except ValueError as error:
                code = str(error)
                if code not in {"reading_too_old", "reading_in_future"}:
                    raise
                results.append(self._result(reading.event_id, "rejected", code))
                continue

            digest = checksum(reading)
            stored = state.readings.get(reading.event_id)
            if stored is not None:
                if stored.checksum == digest:
                    results.append(self._result(reading.event_id, "duplicate", None))
                else:
                    results.append(self._result(reading.event_id, "rejected", "event_id_conflict"))
                continue

            prior = state.sensor_readings.get(reading.sensor_id, [])
            latest = max(
                (row.effective_at or row.observed_at for row in prior),
                default=None,
            )
            out_of_order = latest is not None and timing.effective_at < latest
            stored_reading = SensorReading(
                event_id=reading.event_id,
                sensor_id=reading.sensor_id,
                sensor_ref=sensor.sensor_ref,
                sensor_type=sensor.sensor_type,
                observed_at=reading.observed_datetime(),
                value=reading.value.quantize(Decimal("0.0001")),
                unit=reading.unit,
                quality=reading.quality,
                source=reading.source,
                simulated=reading.simulated,
                checksum=digest,
                received_at=now,
                effective_at=timing.effective_at,
                correlation_id=correlation_id,
                clock_skew_adjusted=timing.clock_skew_adjusted,
                out_of_order=out_of_order,
            )
            state.readings[reading.event_id] = stored_reading
            state.sensor_readings.setdefault(reading.sensor_id, []).append(stored_reading)
            accepted.append(stored_reading)
            results.append(self._result(reading.event_id, "accepted", None))

        for household_id, zone_id in sorted(
            {
                (state.sensors[row.sensor_id].household_id, state.sensors[row.sensor_id].zone_id)
                for row in accepted
            }
        ):
            incident_ids.extend(
                self._evaluate_zone(state, household_id, zone_id, now, correlation_id)
            )

        return {"results": results, "incident_ids": incident_ids}

    @staticmethod
    def _evaluate_zone(
        state: HomeState,
        household_id: UUID,
        zone_id: str,
        now: datetime,
        correlation_id: str,
    ) -> list[str]:
        sensors = {
            sensor_id: sensor
            for sensor_id, sensor in state.sensors.items()
            if sensor.household_id == household_id and sensor.zone_id == zone_id
        }
        readings = [
            reading for sensor_id in sensors for reading in state.sensor_readings.get(sensor_id, [])
        ]
        state_key = f"{household_id}:{zone_id}"
        previous = state.rule_states.get(state_key, ())
        outcome = evaluate_rules(readings, now, zone_id=zone_id, previous_states=previous)
        state.rule_states[state_key] = outcome.states

        changes: list[str] = []
        rule_by_id = {rule.rule_id: rule for rule in RULES}
        active_refs = {
            (rule_state.rule_id, rule_state.sensor_ref)
            for rule_state in outcome.states
            if rule_state.active
        }
        for draft in outcome.incidents:
            signal_rows: list[dict[str, object]] = []
            for rule_id in draft.signal_rule_ids:
                rule = rule_by_id.get(rule_id)
                if rule is None:
                    continue
                refs = {
                    sensor_ref
                    for active_rule_id, sensor_ref in active_refs
                    if active_rule_id == rule_id
                }
                matching = sorted(
                    (
                        row
                        for row in readings
                        if row.sensor_ref in refs
                        and row.sensor_type is rule.sensor_type
                        and row.quality.value == "good"
                        and row.simulated is True
                        and is_current(
                            row.effective_at or row.observed_at,
                            now,
                            SENSOR_CATALOG[rule.sensor_type].max_age_seconds,
                        )
                    ),
                    key=lambda row: (
                        row.effective_at or row.observed_at,
                        str(row.event_id),
                    ),
                )
                if matching:
                    for row in matching[-rule.trigger_count :]:
                        signal_rows.append(
                            {
                                "event_id": str(row.event_id),
                                "sensor_id": str(row.sensor_id),
                                "rule_id": rule_id,
                                "role": "trigger",
                                "value": format(row.value, ".4f"),
                                "unit": row.unit,
                                "observed_at": row.observed_at.isoformat(),
                                "sensor_type": row.sensor_type.value,
                                "source": row.source.value,
                                "quality": row.quality.value,
                                "checksum": row.checksum,
                                "simulated": True,
                            }
                        )
            if not signal_rows:
                continue
            index = (household_id, zone_id, draft.hazard_type.value)
            incident_id = state.incident_index.get(index)
            incident = None if incident_id is None else state.incidents.get(incident_id)
            if incident is None or incident.get("status") not in {"open", "acknowledged"}:
                incident_id = uuid4()
                incident = {
                    "incident_id": str(incident_id),
                    "household_id": str(household_id),
                    "zone_id": zone_id,
                    "hazard_type": draft.hazard_type.value,
                    "severity": draft.severity.value,
                    "status": "open",
                    "assessment_basis": draft.assessment_basis,
                    "ambiguity_codes": list(draft.ambiguity_codes),
                    "signals": signal_rows,
                    "opened_at": now.isoformat(),
                    "catalog_version": "home-rules-v1",
                    "simulated": True,
                    "correlation_id": correlation_id,
                    "reopen_count": 0,
                }
                state.incidents[incident_id] = incident
                state.incident_index[index] = incident_id
                changes.append(str(incident_id))
            else:
                severity_order = {
                    Severity.LOW.value: 0,
                    Severity.MEDIUM.value: 1,
                    Severity.HIGH.value: 2,
                    Severity.CRITICAL.value: 3,
                }
                previous_severity = incident["severity"]
                if severity_order[draft.severity.value] > severity_order[incident["severity"]]:
                    incident["severity"] = draft.severity.value
                if draft.assessment_basis == "deterministic":
                    incident["assessment_basis"] = "deterministic"
                    incident["ambiguity_codes"] = []
                else:
                    incident["ambiguity_codes"] = sorted(
                        set(incident["ambiguity_codes"]) | set(draft.ambiguity_codes)
                    )
                    incident["assessment_basis"] = "ambiguous"
                existing_signal_ids = {signal["event_id"] for signal in incident["signals"]}
                new_signals = [
                    signal
                    for signal in signal_rows
                    if signal["event_id"] not in existing_signal_ids
                ]
                if new_signals or incident["severity"] != previous_severity:
                    incident["signals"].extend(new_signals)
                    changes.append(str(incident_id))
        return changes

    @staticmethod
    def _result(event_id: UUID | None, status: str, error_code: str | None) -> dict[str, object]:
        return {"event_id": event_id, "status": status, "error_code": error_code}

    @staticmethod
    def _enforce_rate_limits(
        state: HomeState,
        batch: list[tuple[ReadingIn, UUID]],
        now: datetime,
        *,
        sensor_limit: int,
        household_limit: int,
    ) -> None:
        cutoff = now - timedelta(seconds=60)
        sensor_counts = Counter(str(reading.sensor_id) for reading, _ in batch)
        household_counts = Counter(str(household_id) for _, household_id in batch)
        checks = [
            (f"sensor:{sensor_id}", count, sensor_limit)
            for sensor_id, count in sensor_counts.items()
        ] + [
            (f"household:{household_id}", count, household_limit)
            for household_id, count in household_counts.items()
        ]
        updates: dict[str, list[datetime]] = {}
        for key, incoming, limit in checks:
            recent = [item for item in state.rate_events.get(key, []) if item >= cutoff]
            if len(recent) + incoming > limit:
                oldest = min(recent, default=now)
                retry_after = max(
                    1,
                    min(60, int((oldest + timedelta(seconds=60) - now).total_seconds())),
                )
                raise RateLimitExceeded(retry_after)
            updates[key] = recent + [now] * incoming
        state.rate_events.update(updates)
