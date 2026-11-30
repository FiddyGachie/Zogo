"""``GET /api/v1/health`` and ``GET /api/v1/ready`` (Requirements 10.1 to 10.5, 10.9).

Neither route needs authentication. Bodies hold only ``status`` and ``checks`` with fixed strings.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from platform_core.registry import AppLoadResult
from pydantic import BaseModel, ConfigDict

from ..readiness import CheckValue, ReadinessProbe, evaluate_readiness


class HealthBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]


class ReadyChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: CheckValue
    migrations: CheckValue
    apps: CheckValue


class ReadyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "not_ready"]
    checks: ReadyChecks


def _value(passed: bool) -> CheckValue:
    return "ok" if passed else "fail"


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/health", response_model=HealthBody)
    async def health() -> HealthBody:
        return HealthBody(status="ok")

    @router.get("/ready", response_model=ReadyBody, responses={503: {"model": ReadyBody}})
    async def ready(request: Request) -> JSONResponse:
        probe: ReadinessProbe = request.app.state.readiness_probe
        load_result: AppLoadResult = request.app.state.app_load_result
        report = await evaluate_readiness(probe, load_result)
        body = ReadyBody(
            status="ready" if report.ready else "not_ready",
            checks=ReadyChecks(
                database=_value(report.database),
                migrations=_value(report.migrations),
                apps=_value(report.apps),
            ),
        )
        return JSONResponse(body.model_dump(), status_code=200 if report.ready else 503)

    return router
