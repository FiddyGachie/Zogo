"""Strict domain enums, models and errors for the mission engine."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MissionState(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    VERIFYING = "verifying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NEEDS_ATTENTION = "needs_attention"


class StateReason(StrEnum):
    USER_CANCELLED = "user_cancelled"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    PLAN_REJECTED = "plan_rejected"
    TOOL_FAILED = "tool_failed"
    VERIFICATION_FAILED = "verification_failed"
    TERMINAL_HOOK_FAILED = "terminal_hook_failed"


class Trigger(StrEnum):
    CLAIM = "claim"
    PLAN_ACCEPTED = "plan_accepted"
    PLAN_REJECTED = "plan_rejected"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_DECIDED = "approval_decided"
    APPROVAL_FAILED = "approval_failed"
    TASKS_FINISHED = "tasks_finished"
    EXECUTION_FAILED = "execution_failed"
    OUTCOME_UNKNOWN = "outcome_unknown"
    VERIFICATION_DONE = "verification_done"
    CANCEL_COMPLETE = "cancel_complete"
    RECONCILE_RESUME = "reconcile_resume"
    RECONCILE_CONFIRM_APPLIED = "reconcile_confirm_applied"
    RECONCILE_MARK_FAILED = "reconcile_mark_failed"
    RECONCILE_CANCEL = "reconcile_cancel"
    LEASE_EXPIRED = "lease_expired"
    DEADLINE_PASSED = "deadline_passed"
    TERMINAL_HOOK_FAILED = "terminal_hook_failed"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    NEEDS_ATTENTION = "needs_attention"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"
    CONSUMED = "consumed"
    WITHDRAWN = "withdrawn"


class IntentStatus(StrEnum):
    INTENDED = "intended"
    RECEIPTED = "receipted"
    CONFIRMED_APPLIED = "confirmed_applied"
    CONFIRMED_NOT_APPLIED = "confirmed_not_applied"
    UNRESOLVED = "unresolved"


class Sensitivity(StrEnum):
    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"
    SECURITY_CONTROL = "security_control"
    PRODUCTION_CHANGE = "production_change"
    DEVICE_ACTUATION = "device_actuation"


class EvidenceLabel(StrEnum):
    OBSERVED = "observed"
    REPORTED = "reported"
    INFERRED = "inferred"
    ASSUMED = "assumed"
    DISPUTED = "disputed"


class ActorKind(StrEnum):
    USER = "user"
    SYSTEM = "system"
    AGENT_RUNTIME = "agent_runtime"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolRegistration(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    input_schema: dict[str, object]
    output_schema: dict[str, object]
    permissions: frozenset[str]
    sensitivity: Sensitivity
    idempotent_safe: bool
    description: str = Field(min_length=1, max_length=500)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    approval_mandatory: bool = False
    db_writing: bool = False
    db_writing_schema: str | None = None


class DbWriting(StrictModel):
    lease_epoch: int = Field(ge=1)
    lease_owner: str = Field(min_length=1)


class ActionContext(StrictModel):
    tenant_id: UUID
    app_id: str = Field(min_length=1)
    actor_issuer: str = Field(min_length=1)
    actor_subject: str = Field(min_length=1)
    actor_role: str = Field(min_length=1)
    mission_id: UUID
    tool_name: str = Field(min_length=1)
    tool_version: str = Field(min_length=1)
    resource: str = Field(min_length=1)
    operation: str = Field(min_length=1)


class PolicyDecision(StrictModel):
    decision: Literal["allow", "deny", "require_approval"]
    reason_code: str
    policy_version: int = Field(ge=1)
    approval_ttl_seconds: int | None = Field(default=None, ge=60, le=86400)
    rule_id: str | None = None
    allow_self_approval: bool = False


class NewEvidence(StrictModel):
    label: EvidenceLabel
    source: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    checksum: str = Field(min_length=1)
    content_ref: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class ReportModel(StrictModel):
    mission_id: UUID
    objective: str = Field(min_length=1, max_length=2000)
    state: MissionState
    evidence: list[NewEvidence] = Field(default_factory=list)


class InvalidTransitionError(Exception):
    pass


class MissionVersionConflict(Exception):
    pass


class StaleLeaseError(Exception):
    pass


class PlanRejected(Exception):
    pass


class FindingWithoutEvidenceError(Exception):
    pass


class InconsistentReportError(Exception):
    pass


class ToolRegistrationError(Exception):
    pass


class TerminalHookError(Exception):
    pass


class ScopeViolationError(Exception):
    pass


class FloatInParametersError(Exception):
    pass
