"""Mission routes: create, read, events, evidence, report, cancel, reconcile, approvals.

Handlers are thin. They authenticate, derive tenant and app on the server, check what the create
service does not (Mission_Type registration, inputs schema, capabilities, startup self-check), call
a port from ``app.state`` and map errors to the Error_Envelope. The ports are wired by
``zogo_api.mission_wiring``. A route whose port is not wired answers 503 ``feature_disabled``.
No SQL and no engine is imported here (R6.2).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Final, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from mission_core.domain.action_hash import request_hash
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import FloatInParametersError
from mission_core.domain.reconcile import ReconcileAction
from mission_core.domain.report import ReportSnapshot, build_report
from mission_core.services.approval_ports import ApprovalDecider
from mission_core.services.approval_service import ApprovalActor
from mission_core.services.cancel_ports import (
    MAX_CANCEL_REASON_CHARS,
    CancelActor,
    CancelCommand,
    CancelError,
    CancelResult,
)
from mission_core.services.create_ports import (
    IDEMPOTENCY_KEY_PATTERN,
    MAX_OBJECTIVE_CHARS,
    CreateActor,
    CreateCommand,
    CreateError,
    CreateErrorCode,
    CreateResult,
)
from mission_core.services.mission_catalog import MissionCatalog, inputs_violations
from mission_core.services.mission_read_ports import (
    EventView,
    EvidenceView,
    MissionDetail,
    MissionReader,
)
from mission_core.services.reconcile_cancel import RECONCILE_ROLES
from mission_core.services.reconcile_ports import (
    MAX_EVIDENCE_IDS,
    MAX_RATIONALE_CHARS,
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileResult,
)
from platform_core.permissions import Permission, Role
from platform_core.request_context import RequestContext
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..dependencies import require, require_app, require_roles
from ..errors import ApiError

IDEMPOTENCY_HEADER: Final = "Idempotency-Key"
REPLAY_HEADER: Final = "Idempotent-Replay"
EvidenceLabel = Literal["observed", "reported", "inferred", "assumed", "disputed"]

CREATE_ROLES: Final = (Role.MEMBER, Role.ADMIN, Role.OWNER)


class MissionAvailability(Protocol):
    """The startup self-check report as the route layer sees it (R25.7)."""

    def is_mission_type_available(self, mission_type: str) -> bool: ...


class MissionCreator(Protocol):
    """``MissionService.create`` bound to a transaction (blocking; called in a thread)."""

    def create(
        self, tenant_id: UUID, app_id: str, actor: CreateActor, cmd: CreateCommand
    ) -> CreateResult: ...


class MissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_type: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=MAX_OBJECTIVE_CHARS)
    inputs: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _drop_tenant_id(cls, data: object) -> object:
        # ``reject_client_tenant_id`` already refused a tenant_id that differs from the context.
        # An equal value is allowed and ignored (R5.9), so it must not reach the strict model.
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if key != "tenant_id"}
        return data


class CreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    state: str
    mission_type: str
    app_id: str
    correlation_id: str
    created_at: datetime
    deadline_at: datetime


class TaskResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    name: str
    status: str
    attempt_count: int
    depends_on: list[str]
    correlation_id: str


class PendingApprovalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_id: str
    action_summary: dict[str, Any]
    expires_at: datetime


class MissionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    mission_type: str
    app_id: str
    objective: str
    state: str
    state_reason: str
    cancel_requested: bool
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    deadline_at: datetime
    tasks: list[TaskResponse]
    pending_approvals: list[PendingApprovalResponse]


class EventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    sequence: int
    event_type: str
    correlation_id: str
    actor_kind: str
    payload: dict[str, Any]
    created_at: datetime


class EventsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    after_sequence: int
    limit: int
    events: list[EventResponse]


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    label: str
    source: str | None
    locator: str | None
    checksum: str | None
    content_ref: str | None
    collected_at: datetime
    observed_at: datetime | None
    fresh_until: datetime | None
    confidence: str | None
    classification: str | None
    provenance: dict[str, Any]
    collector: str | None


class EvidenceListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    label: str | None
    limit: int
    evidence: list[EvidenceResponse]


# Fixed message per create error code; nothing from the request or the exception is echoed.
_CREATE_MESSAGES: dict[CreateErrorCode, str] = {
    "validation_error": "Request validation failed",
    "forbidden": "Forbidden",
    "invalid_mission_type": "This mission type has no required verification rule",
    "idempotency_key_conflict": "The Idempotency-Key was used with a different request",
    "mission_quota_exceeded": "The active mission limit has been reached",
}


def _port(request: Request, name: str, feature: str) -> Any:
    """The wired port ``name`` from ``app.state``, or 503 ``feature_disabled`` when unwired."""
    port = getattr(request.app.state, name, None)
    if port is None:
        raise ApiError("feature_disabled", f"{feature} is not available")
    return port


def _not_found() -> ApiError:
    # One shape for a missing mission, another tenant's and another app's (R20.6).
    return ApiError("not_found", "Not found")


def _validation(loc: Sequence[str | int], msg: str) -> ApiError:
    return ApiError(
        "validation_error", "Request validation failed", details=[{"loc": list(loc), "msg": msg}]
    )


def _detail_response(row: MissionDetail) -> MissionResponse:
    return MissionResponse(
        mission_id=str(row.mission_id),
        mission_type=row.mission_type,
        app_id=row.app_id,
        objective=row.objective,
        state=row.state,
        state_reason=row.state_reason,
        cancel_requested=row.cancel_requested,
        correlation_id=row.correlation_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        deadline_at=row.deadline_at,
        tasks=[
            TaskResponse(
                task_id=str(task.task_id),
                name=task.name,
                status=task.status,
                attempt_count=task.attempt_count,
                depends_on=[str(dep) for dep in task.depends_on],
                correlation_id=task.correlation_id,
            )
            for task in row.tasks
        ],
        pending_approvals=[
            PendingApprovalResponse(
                approval_id=str(item.approval_id),
                action_summary=item.action_summary,
                expires_at=item.expires_at,
            )
            for item in row.pending_approvals
        ],
    )


def _event_response(event: EventView) -> EventResponse:
    return EventResponse(
        event_id=str(event.event_id),
        sequence=event.sequence,
        event_type=event.event_type,
        correlation_id=event.correlation_id,
        actor_kind=event.actor_kind,
        payload=event.payload,
        created_at=event.created_at,
    )


def _evidence_response(item: EvidenceView) -> EvidenceResponse:
    return EvidenceResponse(
        evidence_id=str(item.evidence_id),
        label=item.label,
        source=item.source,
        locator=item.locator,
        checksum=item.checksum,
        content_ref=item.content_ref,
        collected_at=item.collected_at,
        observed_at=item.observed_at,
        fresh_until=item.fresh_until,
        confidence=item.confidence,
        classification=item.classification,
        provenance=item.provenance,
        collector=item.collector,
    )


class MissionReconciler(Protocol):
    """``SqlMissionReconciler`` as the route layer sees it (blocking; called in a thread)."""

    def reconcile(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult: ...


class ReconcileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ReconcileAction
    rationale: str = Field(min_length=1, max_length=MAX_RATIONALE_CHARS)
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=MAX_EVIDENCE_IDS)


class ReconcileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    state: str
    state_reason: str


# Every ReconcileError code is also an error.code of the error table (409, 422, 403, 404, 500).
_RECONCILE_MESSAGES: dict[str, str] = {
    "not_found": "Not found",
    "validation_error": "Invalid reconciliation request",
    "forbidden": "Only an admin or owner can reconcile a mission",
    "mission_not_in_needs_attention": "The mission is not waiting for reconciliation",
    "reconcile_action_not_applicable": "This action does not apply to the mission",
    "reconciliation_evidence_required": "Observed evidence for every open action is required",
    "internal_error": "Internal server error",
}


class MissionCanceller(Protocol):
    """``SqlMissionCanceller`` as the route layer sees it (blocking; called in a thread)."""

    def cancel(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult: ...


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=MAX_CANCEL_REASON_CHARS)


class CancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    state: str
    cancel_requested: bool


_CANCEL_MESSAGES: dict[str, str] = {
    "not_found": "Not found",
    "validation_error": "Invalid cancellation request",
    "forbidden": "You may not cancel this mission",
    "mission_terminal": "The mission has already finished",
    "reconciliation_required": "The mission needs reconciliation before it can be cancelled",
    "internal_error": "Internal server error",
}


APPROVER_API_ROLES: Final = (Role.ADMIN, Role.OWNER)
MAX_APPROVAL_RATIONALE_CHARS: Final = 1000


class ApprovalDecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "deny"]
    rationale: str = Field(min_length=1, max_length=MAX_APPROVAL_RATIONALE_CHARS)


class ApprovalDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_id: str
    mission_id: str
    status: Literal["approved", "denied"]
    approver_subject: str
    decided_at: datetime
    action_summary: dict[str, Any]  # the immutable summary stored at request time
    correlation_id: str


_LOG = logging.getLogger(__name__)

# A refusal answers with a fixed message; nothing of the approval is echoed on an error.
_APPROVAL_MESSAGES: dict[str, str] = {
    "ok": "Internal server error",
    "not_found": "Not found",
    "forbidden": "Only an admin or owner can decide an approval",
    "self_approval_forbidden": "You may not approve your own request",
    "approval_not_pending": "The approval has already been decided or has ended",
    "approval_expired": "The approval has expired",
}


def build_router() -> APIRouter:
    router = APIRouter()

    @router.post("/missions", status_code=201, response_model=CreateResponse)
    async def create_mission(
        body: MissionCreate,
        request: Request,
        response: Response,
        ctx: Annotated[RequestContext, Depends(require_roles(*CREATE_ROLES))],
        app_id: Annotated[str, Depends(require_app)],
        idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER)] = None,
    ) -> CreateResponse:
        creator: MissionCreator = _port(request, "mission_creator", "Mission creation")
        catalog: MissionCatalog = _port(request, "mission_catalog", "Mission creation")
        if idempotency_key is None or IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key) is None:
            raise _validation(["header", IDEMPOTENCY_HEADER], "Invalid or missing header")

        spec = catalog.get(app_id, body.mission_type)
        if spec is None:
            raise ApiError("unknown_mission_type", "Unknown mission type for this app")
        registry = getattr(request.app.state, "registry", None)
        manifest = registry.get(app_id) if registry is not None else None
        granted = frozenset(manifest.required_permissions) if manifest is not None else frozenset()
        if not set(spec.required_capabilities) <= granted:
            raise ApiError("capability_not_permitted", "The app does not grant this capability")
        violations = inputs_violations(spec.inputs_schema, body.inputs)
        if violations:
            raise ApiError("validation_error", "Request validation failed", details=violations)
        report: MissionAvailability | None = getattr(request.app.state, "policy_startup", None)
        if report is not None and not report.is_mission_type_available(body.mission_type):
            raise ApiError("feature_disabled", "This mission type is currently disabled")

        try:
            digest = request_hash(
                {
                    "mission_type": body.mission_type,
                    "objective": body.objective,
                    "inputs": body.inputs,
                }
            )
        except FloatInParametersError:
            raise _validation(["body", "inputs"], "Floating-point values are not allowed") from None

        settings = request.app.state.settings
        command = CreateCommand(
            mission_id=uuid4(),
            app_id=app_id,
            mission_type=body.mission_type,
            objective=body.objective,
            request_hash=digest,
            idempotency_key=idempotency_key,
            deadline_seconds=settings.mission_deadline_seconds,
            max_active_missions=settings.max_active_missions_per_tenant,
            tasks=spec.tasks,
        )
        actor = CreateActor(IdentityKey(ctx.issuer, ctx.subject), ctx.correlation_id)
        try:
            result = await run_in_threadpool(creator.create, ctx.tenant_id, app_id, actor, command)
        except CreateError as exc:
            raise ApiError(exc.code, _CREATE_MESSAGES[exc.code]) from exc
        if result.replay:
            response.status_code = 200
            response.headers[REPLAY_HEADER] = "true"
        mission = result.mission
        return CreateResponse(
            mission_id=str(mission.mission_id),
            state=mission.state.value,
            mission_type=mission.mission_type,
            app_id=mission.app_id,
            correlation_id=mission.correlation_id,
            created_at=mission.created_at,
            deadline_at=mission.deadline_at,
        )

    @router.get("/missions/{mission_id}", response_model=MissionResponse)
    async def read_mission(
        mission_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> MissionResponse:
        reader: MissionReader = _port(request, "mission_reader", "Mission reads")
        row = await run_in_threadpool(reader.get_mission, ctx.tenant_id, app_id, mission_id)
        if row is None:
            raise _not_found()
        return _detail_response(row)

    @router.get("/missions/{mission_id}/events", response_model=EventsResponse)
    async def mission_events(
        mission_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        after_sequence: Annotated[int, Query(ge=0, le=2147483647)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> EventsResponse:
        reader: MissionReader = _port(request, "mission_reader", "Mission reads")
        events = await run_in_threadpool(
            reader.list_events, ctx.tenant_id, app_id, mission_id, after_sequence, limit
        )
        if events is None:
            raise _not_found()
        return EventsResponse(
            mission_id=str(mission_id),
            after_sequence=after_sequence,
            limit=limit,
            events=[_event_response(event) for event in events],
        )

    @router.get("/missions/{mission_id}/evidence", response_model=EvidenceListResponse)
    async def mission_evidence(
        mission_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        label: Annotated[EvidenceLabel | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> EvidenceListResponse:
        reader: MissionReader = _port(request, "mission_reader", "Mission reads")
        items = await run_in_threadpool(
            reader.list_evidence, ctx.tenant_id, app_id, mission_id, label, limit
        )
        if items is None:
            raise _not_found()
        return EvidenceListResponse(
            mission_id=str(mission_id),
            label=label,
            limit=limit,
            evidence=[_evidence_response(item) for item in items],
        )

    @router.get("/missions/{mission_id}/report")
    async def mission_report(
        mission_id: UUID,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> dict[str, object]:
        reader: MissionReader = _port(request, "mission_reader", "Mission reads")
        row = await run_in_threadpool(reader.get_mission, ctx.tenant_id, app_id, mission_id)
        if row is None:
            raise _not_found()
        return build_report(
            ReportSnapshot(
                mission_id=str(row.mission_id),
                objective=row.objective,
                state=row.state,
                findings=(),
                evidence={},
                uncertainties=("No independent evidence has been collected.",),
            )
        )

    @router.post("/missions/{mission_id}/cancel", response_model=CancelResponse)
    async def cancel_mission(
        mission_id: UUID,
        request: Request,
        response: Response,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
        body: CancelBody | None = None,
    ) -> CancelResponse:
        canceller: MissionCanceller | None = getattr(request.app.state, "mission_canceller", None)
        if canceller is None:
            raise ApiError("feature_disabled", "Cancellation is not available")
        actor = CancelActor(IdentityKey(ctx.issuer, ctx.subject), ctx.correlation_id)
        command = CancelCommand(reason=None if body is None else body.reason)
        try:
            result = await run_in_threadpool(
                canceller.cancel, ctx.tenant_id, app_id, actor, mission_id, command
            )
        except CancelError as exc:
            raise ApiError(exc.code, _CANCEL_MESSAGES[exc.code]) from exc
        response.status_code = 200 if result.completed else 202
        return CancelResponse(
            mission_id=str(result.mission_id),
            state=result.state.value,
            cancel_requested=result.cancel_requested,
        )

    @router.post("/missions/{mission_id}/reconcile", response_model=ReconcileResponse)
    async def reconcile_mission(
        mission_id: UUID,
        body: ReconcileBody,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> ReconcileResponse:
        reconciler: MissionReconciler | None = getattr(
            request.app.state, "mission_reconciler", None
        )
        if reconciler is None:
            raise ApiError("feature_disabled", "Reconciliation is not available")
        if ctx.role not in RECONCILE_ROLES:  # early refusal; the service rechecks the membership
            raise ApiError("forbidden", "Only an admin or owner can reconcile a mission")
        command = ReconcileCommand(
            action=body.action,
            rationale=body.rationale,
            evidence_ids=tuple(body.evidence_ids),
        )
        actor = ReconcileActor(IdentityKey(ctx.issuer, ctx.subject), ctx.correlation_id)
        try:
            result = await run_in_threadpool(
                reconciler.reconcile, ctx.tenant_id, app_id, actor, mission_id, command
            )
        except ReconcileError as exc:
            raise ApiError(exc.code, _RECONCILE_MESSAGES[exc.code]) from exc
        return ReconcileResponse(
            mission_id=str(result.mission_id),
            state=result.state.value,
            state_reason=result.state_reason,
        )

    @router.post("/approvals/{approval_id}/decision", response_model=ApprovalDecisionResponse)
    async def approval_decision(
        approval_id: UUID,
        body: ApprovalDecisionBody,
        request: Request,
        ctx: Annotated[RequestContext, Depends(require_roles(*APPROVER_API_ROLES))],
        app_id: Annotated[str, Depends(require_app)],
    ) -> ApprovalDecisionResponse:
        decider: ApprovalDecider = _port(request, "approval_decider", "Approval decisions")
        # Role comes from the persisted membership; the service rechecks it. Tenant and app come
        # from the context, so an approval of another tenant or app is simply "not found".
        actor = ApprovalActor(
            identity=IdentityKey(ctx.issuer, ctx.subject),
            role=ctx.role.value,
            actor_kind="user",
            correlation_id=ctx.correlation_id,
        )
        try:
            outcome = await run_in_threadpool(
                decider.decide,
                ctx.tenant_id,
                app_id,
                actor,
                approval_id,
                body.decision,
                body.rationale,
            )
        except Exception as exc:
            # Class name and correlation id only: exception text can carry SQL parameters.
            _LOG.error(
                "approval decision failed: %s correlation_id=%s",
                type(exc).__name__,
                ctx.correlation_id,
            )
            raise
        code = outcome.code
        approval = outcome.result.approval
        if code != "ok" or approval is None:
            raise ApiError(code if code != "ok" else "internal_error", _APPROVAL_MESSAGES[code])
        return ApprovalDecisionResponse(
            approval_id=str(approval.approval_id),
            mission_id=str(approval.mission_id),
            status="approved" if body.decision == "approve" else "denied",
            approver_subject=ctx.subject,
            decided_at=outcome.decided_at,
            action_summary=approval.action_summary,
            correlation_id=ctx.correlation_id,
        )

    return router
