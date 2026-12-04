"""Ports and value objects used by ``WorkerRunner``.

The runner holds no SQL. Every persistence step goes through ``RunnerStore``, whose
implementation opens the scoped, lease-fenced transaction (``FencedTx``). The write and
verification stages are interfaces: ``ActionExecutorPort`` is filled by task 8.1 and
``VerifierPort`` by ``VerificationService`` (task 11.4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from agent_runtime.schemas.request_result import AgentResult

from mission_core.domain.models import MissionState
from mission_core.domain.plan import Plan
from mission_core.services.tool_invoker import InvocationScope, ToolCallResult

IntentState = Literal["none", "intended", "receipted", "unresolved"]
TERMINAL_STATES = frozenset({MissionState.SUCCEEDED, MissionState.FAILED, MissionState.CANCELLED})


@dataclass(frozen=True)
class MissionView:
    mission_id: UUID
    tenant_id: UUID
    app_id: str
    mission_type: str
    objective: str
    state: MissionState
    version: int
    deadline_at: datetime
    correlation_id: str
    request_hash: str = ""
    cancel_requested_at: datetime | None = None
    terminal_hook_failures: int = 0


@dataclass(frozen=True)
class TaskRow:
    task_id: UUID
    name: str
    status: str
    tool_name: str
    tool_version: str
    input: dict[str, object] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    attempt_count: int = 0
    idempotent_safe: bool = False
    retry: int = 0  # reconciliations of this task; the idempotency key gets the suffix ``:r{n}``


@dataclass(frozen=True)
class HousekeepingItem:
    """Identifiers and times only, as returned by ``platform.due_missions``."""

    mission: MissionView
    unresolved_intents: int = 0
    approval_expired: bool = False


@dataclass(frozen=True)
class MissionTypeConfig:
    """Server-side allowlist and permissions of one Mission_Type."""

    allowlist: frozenset[tuple[str, str]]
    granted_permissions: frozenset[str]


@dataclass(frozen=True)
class RunnerSettings:
    plan_max_attempts: int = 2
    plan_max_tasks: int = 25
    plan_max_depth: int = 6
    task_max_attempts: int = 3
    token_budget: int = 200000
    cancel_grace_seconds: int = 120


class RunnerStore(Protocol):
    """Lease-fenced persistence. Each method is one atomic, fenced step."""

    def load_mission(self, mission_id: UUID) -> MissionView: ...

    def load_tasks(self, mission_id: UUID) -> list[TaskRow]: ...

    def tokens_used(self, mission_id: UUID) -> int: ...

    def unresolved_intents(self, mission_id: UUID) -> int: ...

    def intent_state(self, task_id: UUID) -> IntentState: ...

    def mark_intent_unresolved(self, task_id: UUID) -> None: ...

    def save_transition(
        self,
        mission: MissionView,
        to_state: MissionState,
        reason: str,
        transition_id: str,
    ) -> MissionView:
        """Write state, event, audit and dispatch effects; raise on version conflict."""
        ...

    def accept_plan(
        self, mission_id: UUID, plan: Plan, idempotent_safe: dict[str, bool]
    ) -> None: ...

    def record_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object]
    ) -> None: ...

    def record_agent_run(self, mission_id: UUID, agent_name: str, result: AgentResult) -> None: ...

    def start_task(self, task_id: UUID) -> int:
        """Set ``running`` and increment ``attempt_count`` in one step; return the new count."""
        ...

    def set_task_status(
        self, task_id: UUID, status: str, output_ref: str | None = None
    ) -> None: ...

    def cancel_pending_tasks(self, mission_id: UUID) -> int: ...

    def expire_pending_approvals(self, mission_id: UUID) -> int: ...

    def due_for_housekeeping(self, limit: int = 100) -> list[HousekeepingItem]: ...


class ToolInvokerPort(Protocol):
    async def call(
        self,
        scope: InvocationScope,
        name: str,
        version: str,
        payload: dict[str, object],
    ) -> ToolCallResult: ...


ActionStatus = Literal["completed", "failed", "awaiting_approval", "unresolved", "policy_denied"]


@dataclass(frozen=True)
class ActionResult:
    status: ActionStatus
    error_code: str | None = None
    output_ref: str | None = None
    provider_call_made: bool = False
    output: dict[str, Any] | None = None


class ActionExecutorPort(Protocol):
    """Filled by task 8.1. Owns intent, approval, receipt and postcondition steps."""

    async def execute(self, scope: InvocationScope, task: TaskRow) -> ActionResult: ...

    async def resume(self, scope: InvocationScope, task: TaskRow) -> ActionResult:
        """Continue a task whose receipt was recorded before a lease loss."""
        ...


CheckStatus = Literal["passed", "failed", "skipped"]


@dataclass(frozen=True)
class CheckRecord:
    """One persisted ``verification_check`` (R18.2)."""

    rule_id: str
    required: bool
    result: CheckStatus
    expected: object = None
    observed: object = None
    reason: str | None = None
    evidence_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class VerificationOutcome:
    every_required_passed: bool = False
    any_required_failed: bool = False
    required_check_incomplete: bool = False
    checks: tuple[CheckRecord, ...] = ()


class VerifierPort(Protocol):
    """Implemented by ``VerificationService`` (task 11.4)."""

    async def verify(self, mission: MissionView) -> VerificationOutcome: ...


@dataclass(frozen=True)
class RunResult:
    outcome: Literal[
        "terminal",
        "needs_attention",
        "awaiting_approval",
        "verifying",
        "cancel_pending",
        "stopped",
        "stale_lease",
        "noop",
    ]
    state: MissionState
    detail: str = ""
