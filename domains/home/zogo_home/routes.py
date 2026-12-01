"""Thin ZOGO Home FastAPI routers."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Annotated, cast
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request
from platform_core.permissions import Permission, Role
from platform_core.request_context import RequestContext
from pydantic import ValidationError
from zogo_api.dependencies import require, require_app
from zogo_api.errors import ApiError

from .clock import SystemClock
from .ingestion import IngestionService, RateLimitExceeded
from .limitations import ASSUMPTIONS, derive_limitations, select_actions
from .models import FailureMode, HouseholdCreate, ReadingIn, SimulationCreate
from .namespace import ZOGO_HOME_NAMESPACE
from .privacy import find_forbidden_field, personal_data_kind, sanitize_text
from .readings import SENSOR_CATALOG, age_seconds, confidence, freshness_state
from .report import build_report
from .repositories import HomeState, InMemoryHomeRepository, SensorRegistration
from .settings import HomeSettings
from .simulator import SCENARIO_DIR, generate_stream, load_scenario

WRITER_ROLES = {Role.ADMIN, Role.OWNER}
MEMBER_ROLES = {Role.MEMBER, Role.ADMIN, Role.OWNER}
SCENARIO_IDS = frozenset(
    {
        "water_leak_basement_v1",
        "water_leak_ambiguous_v1",
        "gas_leak_kitchen_v1",
        "smoke_cooking_v1",
        "fire_suspected_v1",
        "stale_sensor_v1",
        "duplicates_out_of_order_v1",
        "injection_labels_v1",
    }
)


def _home_state(request: Request, ctx: RequestContext, app_id: str) -> HomeState:
    if "app_id" in request.query_params:
        raise ApiError("client_app_id_rejected", "app_id must not be supplied by the client")
    if any(value != str(ctx.tenant_id) for value in request.query_params.getlist("tenant_id")):
        raise ApiError(
            "client_tenant_id_rejected",
            "tenant_id must match the authenticated tenant",
        )
    if app_id != "home":
        raise ApiError("not_found", "Not found")
    settings = getattr(request.app.state, "settings", None)
    if getattr(settings, "env", None) not in {"local", "test"}:
        raise ApiError("storage_unavailable", "Home storage is unavailable")
    module_stores = getattr(request.app.state, "module_stores", {})
    repository = module_stores.get("home", {}).get("home_routes")
    if not isinstance(repository, InMemoryHomeRepository):
        raise ApiError("storage_unavailable", "Home storage is unavailable")
    try:
        return repository.state_for(ctx, app_id)
    except ValueError:
        raise ApiError("not_found", "Not found") from None


async def _read_json_object(request: Request, settings: HomeSettings) -> dict[str, object]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ApiError("unsupported_media_type", "Content-Type must be application/json")
    raw = await request.body()
    if len(raw) > settings.max_body_bytes:
        raise ApiError("payload_too_large", "Request body is too large")
    try:
        body = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError("validation_error", "Validation failed") from None
    if not isinstance(body, dict):
        raise ApiError("validation_error", "Validation failed")
    if "tenant_id" in body:
        raise ApiError("client_tenant_id_rejected", "tenant_id must not be supplied by the client")
    if "app_id" in body:
        raise ApiError("client_app_id_rejected", "app_id must not be supplied by the client")
    return body


def _writer(ctx: RequestContext) -> None:
    if ctx.role not in WRITER_ROLES:
        raise ApiError("forbidden", "Forbidden")


def _household_as_of(state: HomeState, household_id: UUID) -> datetime:
    simulation = next(
        (
            item
            for item in state.simulations.values()
            if item["household_id"] == str(household_id) and item["status"] == "running"
        ),
        None,
    )
    if simulation is None:
        return SystemClock().now()
    return datetime.fromisoformat(str(simulation["virtual_now"]).replace("Z", "+00:00"))


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/home/households")
    async def list_households(
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, object]:
        if not 1 <= limit <= 200 or offset < 0:
            raise ApiError("validation_error", "Validation failed")
        state = _home_state(request, ctx, app_id)
        rows = sorted(
            state.households.values(),
            key=lambda row: str(row["household_id"]),
        )
        return {
            "households": rows[offset : offset + limit],
            "limit": limit,
            "offset": offset,
        }

    @router.post("/home/households", status_code=201)
    async def create_household(
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _writer(ctx)
        state = _home_state(request, ctx, app_id)
        body = await _read_json_object(request, HomeSettings())
        forbidden = find_forbidden_field(body)
        if forbidden is not None:
            raise ApiError(
                "personal_data_field_rejected",
                "Personal data fields are not accepted",
                details=[{"field": forbidden}],
            )
        try:
            payload = HouseholdCreate.model_validate(body)
        except ValidationError:
            raise ApiError("validation_error", "Validation failed") from None
        try:
            ZoneInfo(payload.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ApiError("validation_error", "Validation failed") from None
        for field_name in ("name",):
            value = getattr(payload, field_name)
            if personal_data_kind(value) is not None:
                raise ApiError(
                    "personal_data_detected",
                    "Personal data is not accepted",
                    details=[{"field": field_name}],
                )
        household_id = uuid4()
        if len(state.households) >= 10:
            raise ApiError(
                "registry_limit_exceeded",
                "Household registry limit reached",
                details=[{"entity": "household", "limit": 10}],
            )
        record = {
            "household_id": str(household_id),
            "name": sanitize_text(payload.name, 60),
            "timezone": payload.timezone,
            "region_code": payload.region_code,
            "simulation_mode": False,
            "status": "active",
        }
        state.households[household_id] = record
        return dict(record)

    @router.post("/home/readings")
    async def ingest_readings(
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        if ctx.role not in MEMBER_ROLES:
            raise ApiError("forbidden", "Forbidden")
        settings = HomeSettings()
        body = await _read_json_object(request, settings)
        raw = body.get("readings")
        if not isinstance(raw, list) or not raw:
            raise ApiError("batch_too_large", "The readings batch must not be empty")
        if len(raw) > settings.max_batch_readings:
            raise ApiError("validation_error", "Validation failed")
        state = _home_state(request, ctx, app_id)
        try:
            return IngestionService().ingest(
                raw,
                state=state,
                now=SystemClock().now(),
                correlation_id=ctx.correlation_id,
                accept_real_readings=settings.accept_real_readings,
                max_backfill_seconds=settings.max_backfill_seconds,
                tolerate_skew_seconds=settings.future_skew_tolerate_seconds,
                reject_skew_seconds=settings.future_skew_reject_seconds,
                rate_sensor_per_minute=settings.rate_sensor_per_minute,
                rate_household_per_minute=settings.rate_household_per_minute,
            )
        except RateLimitExceeded as error:
            raise ApiError(
                "rate_limited",
                "Reading rate limit exceeded",
                headers={"Retry-After": str(error.retry_after)},
            ) from None

    @router.get("/home/sensors/{sensor_id}/readings")
    async def sensor_readings(
        sensor_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, object]:
        if not 1 <= limit <= 500 or offset < 0:
            raise ApiError("validation_error", "Validation failed")
        state = _home_state(request, ctx, app_id)
        try:
            parsed_sensor_id = UUID(sensor_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        sensor = state.sensors.get(parsed_sensor_id)
        if sensor is None:
            raise ApiError("not_found", "Not found")
        readings = state.sensor_readings.get(parsed_sensor_id, [])
        ordered = sorted(
            readings,
            key=lambda row: (row.effective_at or row.observed_at, str(row.event_id)),
            reverse=True,
        )
        return {
            "sensor_id": sensor_id,
            "readings": [row.model_dump(mode="json") for row in ordered[offset : offset + limit]],
            "limit": limit,
            "offset": offset,
            "simulated": True,
        }

    @router.post("/home/households/{household_id}/simulations", status_code=201)
    async def create_simulation(
        household_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _writer(ctx)
        state = _home_state(request, ctx, app_id)
        try:
            parsed_household_id = UUID(household_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        household = state.households.get(parsed_household_id)
        if household is None:
            raise ApiError("not_found", "Not found")
        body = await _read_json_object(request, HomeSettings())
        scenario_id = body.get("scenario_id")
        if not isinstance(scenario_id, str) or scenario_id not in SCENARIO_IDS:
            raise ApiError("scenario_unknown", "Unknown simulation scenario")
        failure_mode = body.get("failure_mode")
        if not isinstance(failure_mode, str) or failure_mode not in {
            mode.value for mode in FailureMode
        }:
            raise ApiError("failure_mode_unknown", "Unknown failure mode")
        try:
            simulation_input = SimulationCreate.model_validate(body)
        except ValidationError:
            raise ApiError("validation_error", "Validation failed") from None
        if isinstance(body.get("seed"), bool):
            raise ApiError("validation_error", "Validation failed")
        if any(
            record["household_id"] == str(parsed_household_id) and record["status"] == "running"
            for record in state.simulations.values()
        ):
            raise ApiError("simulation_already_running", "A simulation is already running")
        scenario = load_scenario(SCENARIO_DIR / f"{scenario_id}.json")
        simulation_uuid = uuid4()
        virtual_start = SystemClock().now()
        zone_ref = str(scenario.household_template.get("zone_id", "simulated-zone"))
        for step in scenario.steps:
            sensor_id = uuid5(ZOGO_HOME_NAMESPACE, f"{simulation_uuid}:{step.sensor_ref}")
            state.sensors.setdefault(
                sensor_id,
                SensorRegistration(
                    sensor_id=sensor_id,
                    household_id=parsed_household_id,
                    zone_id=zone_ref,
                    sensor_ref=step.sensor_ref,
                    sensor_type=step.sensor_type,
                ),
            )
        household["simulation_mode"] = True
        simulation_record = {
            "simulation_id": str(simulation_uuid),
            "household_id": household_id,
            "scenario_id": scenario_id,
            "seed": simulation_input.seed,
            "failure_mode": failure_mode,
            "auto_advance": simulation_input.auto_advance,
            "status": "running",
            "simulated": True,
            "virtual_start": virtual_start.isoformat(),
            "virtual_now": virtual_start.isoformat().replace("+00:00", "Z"),
            "virtual_offset_seconds": 0,
        }
        state.simulations[simulation_uuid] = simulation_record
        return dict(simulation_record)

    @router.post("/home/simulations/{simulation_id}/advance")
    async def advance_simulation(
        simulation_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        if ctx.role not in MEMBER_ROLES:
            raise ApiError("forbidden", "Forbidden")
        state = _home_state(request, ctx, app_id)
        try:
            parsed_simulation_id = UUID(simulation_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        simulation = state.simulations.get(parsed_simulation_id)
        if simulation is None:
            raise ApiError("not_found", "Not found")
        body = await _read_json_object(request, HomeSettings())
        if set(body) != {"seconds"}:
            raise ApiError("validation_error", "Validation failed")
        if simulation["status"] != "running":
            raise ApiError("simulation_not_running", "Simulation is not running")
        seconds = body.get("seconds")
        settings = HomeSettings()
        if isinstance(seconds, bool) or not isinstance(seconds, int):
            raise ApiError("validation_error", "Validation failed")
        if seconds < 1 or seconds > settings.sim_max_advance_seconds:
            raise ApiError("advance_too_large", "Simulation advance is outside the allowed range")
        start = datetime.fromisoformat(str(simulation["virtual_start"]))
        from_offset = int(simulation["virtual_offset_seconds"])
        to_offset = from_offset + seconds
        scenario = load_scenario(SCENARIO_DIR / f"{simulation['scenario_id']}.json")
        stream = generate_stream(
            scenario,
            int(simulation["seed"]),
            FailureMode(str(simulation["failure_mode"])),
            parsed_simulation_id,
            start,
            from_offset,
            to_offset,
        )
        batch = [
            ReadingIn(
                event_id=reading.event_id,
                sensor_id=reading.sensor_id,
                observed_at=reading.observed_at.isoformat().replace("+00:00", "Z"),
                value=reading.value,
                unit=reading.unit,
                quality=reading.quality,
                source=reading.source,
                simulated=True,
            )
            for reading in stream
        ]
        virtual_now = start + timedelta(seconds=to_offset)
        result = IngestionService().ingest(
            [reading.model_dump(mode="json") for reading in batch],
            state=state,
            now=virtual_now,
            correlation_id=ctx.correlation_id,
            origin="simulator",
            accept_real_readings=False,
            max_backfill_seconds=settings.max_backfill_seconds,
            tolerate_skew_seconds=settings.future_skew_tolerate_seconds,
            reject_skew_seconds=settings.future_skew_reject_seconds,
            rate_sensor_per_minute=settings.rate_sensor_per_minute,
            rate_household_per_minute=settings.rate_household_per_minute,
        )
        results = cast(list[dict[str, object]], result["results"])
        if any(row["status"] == "rejected" for row in results):
            raise ApiError("validation_error", "A simulated Reading was rejected")
        simulation["virtual_offset_seconds"] = to_offset
        simulation["virtual_now"] = virtual_now.isoformat().replace("+00:00", "Z")
        return {
            "simulation_id": simulation_id,
            "virtual_now": simulation["virtual_now"],
            "emitted": sum(row["status"] == "accepted" for row in results),
            "incident_ids": result["incident_ids"],
            "simulated": True,
        }

    @router.post("/home/simulations/{simulation_id}/stop")
    async def stop_simulation(
        simulation_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _writer(ctx)
        state = _home_state(request, ctx, app_id)
        try:
            parsed_simulation_id = UUID(simulation_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        simulation = state.simulations.get(parsed_simulation_id)
        if simulation is None:
            raise ApiError("not_found", "Not found")
        simulation["status"] = "stopped"
        return dict(simulation)

    @router.get("/home/simulations/{simulation_id}")
    async def get_simulation(
        simulation_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        state = _home_state(request, ctx, app_id)
        try:
            parsed_simulation_id = UUID(simulation_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        simulation = state.simulations.get(parsed_simulation_id)
        if simulation is None:
            raise ApiError("not_found", "Not found")
        return dict(simulation)

    @router.get("/home/households/{household_id}/sensor-status")
    async def household_sensor_status(
        household_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        state = _home_state(request, ctx, app_id)
        try:
            parsed_household_id = UUID(household_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        if parsed_household_id not in state.households:
            raise ApiError("not_found", "Not found")
        as_of = _household_as_of(state, parsed_household_id)
        settings = HomeSettings()
        sensors: list[dict[str, object]] = []
        for sensor in state.sensors.values():
            if sensor.household_id != parsed_household_id:
                continue
            catalog = SENSOR_CATALOG[sensor.sensor_type]
            max_age_seconds = getattr(
                settings,
                f"max_age_{sensor.sensor_type.value}_seconds",
                catalog.max_age_seconds,
            )
            rows = [
                row
                for row in state.sensor_readings.get(sensor.sensor_id, [])
                if row.quality.value != "bad"
            ]
            latest = max(
                rows,
                key=lambda row: (row.effective_at or row.observed_at, str(row.event_id)),
                default=None,
            )
            last_seen_at = None if latest is None else latest.effective_at or latest.observed_at
            quality = None if latest is None else latest.quality
            sensors.append(
                {
                    "sensor_id": str(sensor.sensor_id),
                    "zone_id": sensor.zone_id,
                    "sensor_type": sensor.sensor_type.value,
                    "last_seen_at": None if last_seen_at is None else last_seen_at.isoformat(),
                    "age_seconds": age_seconds(last_seen_at, as_of),
                    "max_age_seconds": max_age_seconds,
                    "freshness_state": freshness_state(
                        last_seen_at,
                        as_of,
                        max_age_seconds,
                        settings.offline_factor,
                    ),
                    "last_value": None if latest is None else format(latest.value, ".4f"),
                    "unit": catalog.unit,
                    "last_quality": None if quality is None else quality.value,
                    "confidence": "0.00" if quality is None else str(confidence(quality)),
                    "source": None if latest is None else latest.source.value,
                    "simulated": sensor.simulated,
                }
            )
        return {"sensors": sensors, "as_of": as_of.isoformat(), "simulated": True}

    @router.get("/home/households/{household_id}/incidents")
    async def list_incidents(
        household_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        status: str | None = None,
        hazard_type: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, object]:
        if not 1 <= limit <= 200 or offset < 0:
            raise ApiError("validation_error", "Validation failed")
        allowed_status = {"open", "acknowledged", "resolved", "dismissed"}
        allowed_hazards = {"water_leak", "gas_leak", "fire_smoke"}
        allowed_severities = {"low", "medium", "high", "critical"}
        if (
            (status is not None and status not in allowed_status)
            or (hazard_type is not None and hazard_type not in allowed_hazards)
            or (severity is not None and severity not in allowed_severities)
        ):
            raise ApiError("validation_error", "Validation failed")
        state = _home_state(request, ctx, app_id)
        try:
            parsed_household_id = UUID(household_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        if parsed_household_id not in state.households:
            raise ApiError("not_found", "Not found")
        incidents = [
            item
            for item in state.incidents.values()
            if item["household_id"] == household_id
            and (status is None or item["status"] == status)
            and (hazard_type is None or item["hazard_type"] == hazard_type)
            and (severity is None or item["severity"] == severity)
        ]
        incidents.sort(key=lambda item: item["opened_at"], reverse=True)
        return {
            "incidents": incidents[offset : offset + limit],
            "limit": limit,
            "offset": offset,
            "simulated": True,
        }

    @router.get("/home/incidents/{incident_id}")
    async def get_incident(
        incident_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        state = _home_state(request, ctx, app_id)
        try:
            parsed_incident_id = UUID(incident_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        incident = state.incidents.get(parsed_incident_id)
        if incident is None:
            raise ApiError("not_found", "Not found")
        household_id = UUID(str(incident["household_id"]))
        as_of = _household_as_of(state, household_id)
        signals: list[dict[str, object]] = []
        freshness_by_sensor: dict[UUID, str] = {}
        degraded = False
        for signal in incident["signals"]:
            event_id = UUID(str(signal["event_id"]))
            sensor_id = UUID(str(signal["sensor_id"]))
            reading = state.readings.get(event_id)
            sensor = state.sensors.get(sensor_id)
            if sensor is None:
                raise ApiError("not_found", "Not found")
            latest = max(
                (
                    row
                    for row in state.sensor_readings.get(sensor_id, [])
                    if row.quality.value != "bad"
                ),
                key=lambda row: (row.effective_at or row.observed_at, str(row.event_id)),
                default=None,
            )
            latest_at = None if latest is None else latest.effective_at or latest.observed_at
            sensor_freshness = freshness_state(
                latest_at,
                as_of,
                getattr(
                    HomeSettings(),
                    f"max_age_{sensor.sensor_type.value}_seconds",
                    SENSOR_CATALOG[sensor.sensor_type].max_age_seconds,
                ),
                HomeSettings().offline_factor,
            )
            freshness_by_sensor[sensor_id] = sensor_freshness
            degraded = degraded or (reading is not None and reading.quality.value == "degraded")
            signals.append(
                {
                    "rule_id": signal["rule_id"],
                    "role": signal["role"],
                    "sensor_id": str(sensor_id),
                    "value": signal["value"],
                    "unit": signal["unit"],
                    "observed_at": signal["observed_at"],
                    "checksum": signal["checksum"],
                    "freshness_state": sensor_freshness,
                    "source": signal["source"],
                    "simulated": True,
                }
            )
        limitations = derive_limitations(
            freshness_states=tuple(freshness_by_sensor.values()),
            ambiguity_codes=tuple(incident["ambiguity_codes"]),
            simulated=bool(incident["simulated"]),
            degraded=degraded,
            no_actuator_available=True,
        )
        timeline = [
            {
                "at": signal["observed_at"],
                "type": "incident_signal",
                "summary": "Rule signal recorded.",
                "simulated": True,
                "link_id": signal["event_id"],
            }
            for signal in incident["signals"]
        ]
        timeline.append(
            {
                "at": incident["opened_at"],
                "type": "incident_opened",
                "summary": "Incident opened.",
                "simulated": True,
                "link_id": incident_id,
            }
        )
        timeline.sort(key=lambda item: (str(item["at"]), str(item["link_id"])))
        return {
            **incident,
            "signals": signals,
            "limitations": [{"code": item.code, "text": item.text} for item in limitations],
            "assumptions": list(ASSUMPTIONS),
            "recommended_actions": [
                {"action_id": item.action_id, "text": item.text}
                for item in select_actions(
                    str(incident["hazard_type"]),
                    str(incident["assessment_basis"]),
                )
            ],
            "containment": {"status": "none", "simulated": True},
            "timeline": timeline,
            "as_of": as_of.isoformat(),
        }

    @router.post("/home/incidents/{incident_id}/containment")
    async def request_containment(
        incident_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        if ctx.role not in MEMBER_ROLES:
            raise ApiError("forbidden", "Forbidden")
        state = _home_state(request, ctx, app_id)
        try:
            parsed_incident_id = UUID(incident_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        if parsed_incident_id not in state.incidents:
            raise ApiError("not_found", "Not found")
        # Containment remains disabled until the worker supplies the mission-engine fenced
        # transaction factory and approval executor. Never emulate approval or physical actuation.
        raise ApiError("containment_disabled", "Simulated containment is not configured")

    @router.get("/home/incidents/{incident_id}/report")
    async def incident_report(
        incident_id: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        state = _home_state(request, ctx, app_id)
        try:
            parsed_incident_id = UUID(incident_id)
        except ValueError:
            raise ApiError("validation_error", "Validation failed") from None
        if parsed_incident_id not in state.incidents:
            raise ApiError("not_found", "Not found")
        projection = await get_incident(incident_id, request, ctx, app_id)
        as_of = datetime.fromisoformat(str(projection["as_of"]).replace("Z", "+00:00"))
        report = build_report(
            parsed_incident_id,
            as_of,
            complete=False,
            incident=projection,
        )
        return report.model_dump(mode="json")

    return router
