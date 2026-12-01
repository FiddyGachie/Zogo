"""FastAPI routes for the ZOGO Cloud MVP vertical slice."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from pydantic import BaseModel, ConfigDict, Field
from zogo_api.dependencies import get_request_context, require_app
from zogo_api.errors import ApiError

from .settings import create_cloud_redactor, load_cloud_settings
from .store import CloudStore


class RepositoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: Literal["github", "local_fixture"]
    full_name: str = Field(min_length=3, max_length=201)
    credential_ref: str = Field(min_length=3, max_length=64)
    default_branch: str = "main"
    criticality: Literal["low", "medium", "high", "critical"] = "medium"


class CriticalityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criticality: str


class AssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str | None = None
    scan_import_ids: list[UUID] = Field(default_factory=list, max_length=10)
    forecast_horizon_days: int | None = None


class RemediationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remediation_type: str


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str
    rationale: str = Field(min_length=1, max_length=2000)


def _store(request: Request) -> CloudStore:
    stores = getattr(request.app.state, "module_stores", {})
    store = stores.get("cloud", {}).get("cloud_routes")
    if not isinstance(store, CloudStore):
        raise RuntimeError("cloud route store is not configured")
    return store


def _require_write(ctx: RequestContext) -> None:
    if ctx.role not in (Role.MEMBER, Role.ADMIN, Role.OWNER):
        raise ApiError("forbidden", "Forbidden")


def _require_admin(ctx: RequestContext) -> None:
    if ctx.role not in (Role.ADMIN, Role.OWNER):
        raise ApiError("forbidden", "Forbidden")


def build_router() -> APIRouter:
    router = APIRouter(prefix="/cloud")

    @router.post("/repositories", status_code=201)
    async def connect_repository(
        body: RepositoryRequest,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _require_admin(ctx)
        try:
            row = _store(request).add_repository(
                ctx.tenant_id, body.model_dump(), correlation_id=ctx.correlation_id
            )
        except ValueError as error:
            code = str(error)
            raise ApiError(
                code if code in ("repository_already_connected",) else "validation_error", code
            ) from None
        return row.model_dump(mode="json")

    @router.get("/repositories")
    async def list_repositories(
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> list[dict[str, object]]:
        return [row.model_dump(mode="json") for row in _store(request).repositories(ctx.tenant_id)]

    @router.get("/repositories/{repository_id}")
    async def get_repository(
        repository_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        try:
            return _store(request).repository(ctx.tenant_id, repository_id).model_dump(mode="json")
        except KeyError:
            raise ApiError("not_found", "Not found") from None

    @router.patch("/repositories/{repository_id}")
    async def patch_repository(
        repository_id: UUID,
        body: CriticalityRequest,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _require_admin(ctx)
        try:
            row = _store(request).update_criticality(ctx.tenant_id, repository_id, body.criticality)
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        except ValueError as error:
            raise ApiError("validation_error", str(error)) from None
        return row.model_dump(mode="json")

    @router.post("/repositories/{repository_id}/scan-imports", status_code=201)
    async def import_scan(
        repository_id: UUID,
        payload: dict[str, Any],
        format_name: str,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _require_write(ctx)
        try:
            row = _store(request).add_scan_import(
                ctx.tenant_id,
                repository_id,
                format_name,
                payload,
                ctx.issuer,
                ctx.subject,
            )
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        except ValueError as error:
            code = str(error)
            raise ApiError("validation_error", code) from None
        return row.model_dump(mode="json")

    @router.get("/repositories/{repository_id}/scan-imports")
    async def list_scan_imports(
        repository_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> list[dict[str, object]]:
        try:
            rows = _store(request).scan_imports(ctx.tenant_id, repository_id)
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        return [row.model_dump(mode="json") for row in rows]

    @router.post("/repositories/{repository_id}/assessments", status_code=201)
    async def start_assessment(
        repository_id: UUID,
        body: AssessmentRequest,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
        response: Response,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, object]:
        _require_write(ctx)
        try:
            store = _store(request)
            replay = (
                store._assessment_idempotency.get((str(ctx.tenant_id), "cloud", idempotency_key))
                if idempotency_key
                else None
            )
            result = store.create_assessment(
                ctx.tenant_id,
                repository_id,
                body.scan_import_ids,
                idempotency_key,
            )
            if replay is not None:
                response.status_code = 200
                response.headers["Idempotent-Replay"] = "true"
            return result
        except KeyError:
            raise ApiError("not_found", "Not found") from None

    @router.get("/findings")
    async def list_findings(
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
        finding_type: str | None = None,
        severity: str | None = None,
        risk_band: str | None = None,
        status: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> list[dict[str, object]]:
        store = _store(request)
        findings = store.findings(ctx.tenant_id)
        risks = {row.finding_id: row for row in store.risks(ctx.tenant_id)}
        result: list[dict[str, object]] = []
        for finding in findings:
            evidence = store.evidence(ctx.tenant_id, finding.evidence_ids)
            risk = risks.get(finding.finding_id)
            if finding_type and finding.finding_type != finding_type:
                continue
            if severity and finding.severity != severity:
                continue
            if status and finding.status != status:
                continue
            if risk_band and (risk is None or risk.risk_band != risk_band):
                continue
            result.append(
                {
                    **finding.model_dump(mode="json"),
                    "risk": risk.model_dump(mode="json") if risk else None,
                    "evidence": [row.model_dump(mode="json") for row in evidence],
                    "limitations": ["runtime_telemetry_not_collected", "exploit_status_unknown"],
                }
            )
        return result[offset : offset + limit]

    @router.get("/findings/{finding_id}")
    async def get_finding(
        finding_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        store = _store(request)
        try:
            finding = store.finding(ctx.tenant_id, finding_id)
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        evidence = store.evidence(ctx.tenant_id, finding.evidence_ids)
        risk = next(
            (row for row in store.risks(ctx.tenant_id) if row.finding_id == finding_id), None
        )
        return {
            **finding.model_dump(mode="json"),
            "risk": risk.model_dump(mode="json") if risk else None,
            "evidence": [row.model_dump(mode="json") for row in evidence],
            "limitations": ["runtime_telemetry_not_collected", "exploit_status_unknown"],
        }

    @router.post("/findings/{finding_id}/remediations", status_code=201)
    async def request_remediation(
        finding_id: UUID,
        body: RemediationRequest,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
        response: Response,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, object]:
        _require_write(ctx)
        store = _store(request)
        replay = (
            store.remediation_for_key(ctx.tenant_id, idempotency_key) if idempotency_key else None
        )
        try:
            row = store.create_remediation(
                ctx.tenant_id,
                finding_id,
                body.remediation_type,
                ctx.issuer,
                ctx.subject,
                idempotency_key,
            )
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        except ValueError as error:
            code = str(error)
            if code in (
                "remediation_already_requested",
                "patch_not_supported_for_finding",
                "remediation_disabled",
            ):
                raise ApiError(code, code.replace("_", " ").title()) from None
            if code == "idempotency_key_conflict":
                raise ApiError(code, "Idempotency key conflict") from None
            raise ApiError("validation_error", code) from None
        if replay is not None:
            response.status_code = 200
            response.headers["Idempotent-Replay"] = "true"
        return row.model_dump(mode="json")

    @router.post("/remediations/{remediation_id}/decision")
    async def decide_remediation(
        remediation_id: UUID,
        body: ApprovalRequest,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _require_admin(ctx)
        if body.decision != "approve":
            raise ApiError("forbidden", "Only approval is supported by the local fixture")
        try:
            row = _store(request).approve_remediation(
                ctx.tenant_id, remediation_id, ctx.issuer, ctx.subject
            )
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        except ValueError as error:
            code = str(error)
            if code == "remediation_policy_misconfigured":
                message = "Remediation is disabled until approval and verification are configured"
                raise ApiError(code, message) from None
            raise ApiError("validation_error", code) from None
        return row.model_dump(mode="json")

    @router.get("/remediations/{remediation_id}")
    async def get_remediation(
        remediation_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        try:
            return (
                _store(request).remediation(ctx.tenant_id, remediation_id).model_dump(mode="json")
            )
        except KeyError:
            raise ApiError("not_found", "Not found") from None

    @router.get("/risk-report")
    async def risk_report(
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        risks = _store(request).risks(ctx.tenant_id)
        return {
            "scope_statement": "ZOGO Cloud imports scan files; no runtime telemetry or live scanner execution.",  # noqa: E501
            "scoring_version": "cloud-risk-v1",
            "complete": True,
            "items": [row.model_dump(mode="json") for row in risks],
            "limitations": ["runtime_telemetry_not_collected", "exploit_status_unknown"],
        }

    @router.get("/assessments/{assessment_id}/graph")
    async def assessment_graph(
        assessment_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        del assessment_id
        return {
            "nodes": [],
            "edges": [],
            "paths": [],
            "limitations": ["runtime_telemetry_not_collected"],
        }

    @router.get("/assessments/{assessment_id}/risk-report")
    async def assessment_risk_report(
        assessment_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        del assessment_id
        risks = _store(request).risks(ctx.tenant_id)
        return {
            "scope_statement": (
                "ZOGO Cloud imports scan files; no runtime telemetry or live scanner execution."
            ),
            "scoring_version": "cloud-risk-v1",
            "complete": True,
            "items": [row.model_dump(mode="json") for row in risks],
            "limitations": ["runtime_telemetry_not_collected", "exploit_status_unknown"],
        }

    @router.get("/assessments/{assessment_id}/forecast")
    async def assessment_forecast(
        assessment_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
        limit: int = Query(default=10, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        del assessment_id, request, ctx, offset, limit
        return {
            "scenarios": [],
            "limitations": ["runtime_telemetry_not_collected"],
        }

    @router.post("/remediations/{remediation_id}/verifications", status_code=201)
    async def verify_remediation(
        remediation_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        _app: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        _require_write(ctx)
        try:
            _store(request).remediation(ctx.tenant_id, remediation_id)
        except KeyError:
            raise ApiError("not_found", "Not found") from None
        raise ApiError(
            "remediation_not_applied",
            "Remediation verification is unavailable until an applied remediation exists",
        )

    return router


class CloudRouteModule:
    def create_store(self) -> CloudStore:
        settings = load_cloud_settings()
        return CloudStore(settings=settings, redactor=create_cloud_redactor())

    def build_router(self) -> APIRouter:
        return build_router()


CLOUD_ROUTES = CloudRouteModule()
