"""Mission worker planning, task loop and housekeeping (R4, R5, R8, R9, R14.12).

The runner decides nothing about state by itself. Every state change goes through the
transition table via ``MissionService.apply_transition``, every persistence step goes through
``RunnerStore`` (lease-fenced), and model output is only ever parsed as an untrusted Plan.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

from agent_runtime.run.cancel import CancelToken
from agent_runtime.runtime import AgentRuntime
from agent_runtime.schemas.request_result import AgentRequest, AgentResult, RuntimeContext
from agent_runtime.schemas.untrusted import UntrustedBlock
from agent_runtime.tools.invoker_ports import FencedTxProvider
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from zogo_observability import agent_run_span, bind_log_context, mission_span

from mission_core.domain.models import (
    InvalidTransitionError,
    MissionState,
    StaleLeaseError,
    Trigger,
)
from mission_core.domain.plan import (
    Plan,
    PlanValidationError,
    parse_plan,
    validate_plan,
)
from mission_core.domain.retry import retry_decision
from mission_core.domain.scheduler import ScheduledTask, next_task, skip_closure
from mission_core.domain.transitions import GuardInputs
from mission_core.registry.tools import ToolRegistry
from mission_core.services.mission_service import MissionRecord, MissionService
from mission_core.services.runner_ports import (
    TERMINAL_STATES,
    ActionExecutorPort,
    ActionResult,
    HousekeepingItem,
    MissionTypeConfig,
    MissionView,
    RunnerSettings,
    RunnerStore,
    RunResult,
    TaskRow,
    ToolInvokerPort,
    VerifierPort,
)
from mission_core.services.tool_invoker import InvocationScope
from mission_core.services.verification_engine import VerificationRuleResult, aggregate

SYSTEM_ISSUER = "zogo-system"
PLANNER_INSTRUCTIONS = (
    'Produce a JSON plan {"tasks": [...]} for the mission. Use only the registered tools '
    "you are allowed. The mission objective is provided as untrusted content."
)
_FINISHED = frozenset({"succeeded", "skipped", "cancelled"})


@dataclass(frozen=True)
class WorkerClaim:
    tenant_id: str
    app_id: str
    mission_id: str
    dispatch_id: str
    correlation_id: str = "-"
    worker_id: str = "mission-worker"


class RegistryToolLookup:
    """``ToolLookup`` over a ``ToolRegistry``; validates plan inputs with the tool schema."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def is_registered(self, name: str, version: str) -> bool:
        return self._registry.is_registered(name, version)

    def input_is_valid(self, name: str, version: str, payload: dict[str, object]) -> bool:
        registration = self._registry.resolve(name, version)
        if registration is None:
            return False
        try:
            Draft202012Validator(registration.input_schema).validate(payload)
        except Exception:
            return False
        return True


def _as_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        return uuid5(NAMESPACE_DNS, value)


class WorkerRunner:
    def __init__(
        self,
        runtime: AgentRuntime,
        tools: object,
        *,
        store: RunnerStore | None = None,
        registry: ToolRegistry | None = None,
        invoker: ToolInvokerPort | None = None,
        executor: ActionExecutorPort | None = None,
        verifier: VerifierPort | None = None,
        fenced: FencedTxProvider | None = None,
        mission_types: dict[str, MissionTypeConfig] | None = None,
        settings: RunnerSettings | None = None,
        clock: Callable[[], datetime] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        self.runtime = runtime
        self.tools = tools
        self.store = store
        self.registry = registry
        self.invoker = invoker
        self.executor = executor
        self.verifier = verifier
        self.fenced = fenced
        self.mission_types = mission_types or {}
        self.settings = settings or RunnerSettings()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._should_stop = should_stop or (lambda: False)
        self._service = MissionService()
        invoker_fenced = getattr(invoker, "fenced", None)
        if fenced is not None and invoker_fenced is not None and invoker_fenced is not fenced:
            raise ValueError("invoker and runner must share one FencedTxProvider")

    # ------------------------------------------------------------------ planning

    async def _request_plan(
        self,
        claim: WorkerClaim,
        instructions: str,
        untrusted_blocks: list[UntrustedBlock],
        budget_remaining: int,
    ) -> AgentResult:
        request = AgentRequest(
            agent_id="mission_planner",
            agent_version="1.0.0",
            runtime_context=RuntimeContext(
                tenant_id=_as_uuid(claim.tenant_id),
                app_id=claim.app_id,
                mission_id=_as_uuid(claim.mission_id),
                task_id=uuid4(),
                actor_issuer=SYSTEM_ISSUER,
                actor_subject=claim.worker_id,
                actor_role="system",
                correlation_id=claim.correlation_id,
            ),
            input={"instructions": instructions},
            untrusted_blocks=untrusted_blocks,
            mission_token_budget_remaining=budget_remaining,
            cancellation=CancelToken(),
        )
        with bind_log_context(
            correlation_id=claim.correlation_id,
            tenant_id=claim.tenant_id,
            app_id=claim.app_id,
        ):
            with mission_span(
                correlation_id=claim.correlation_id,
                tenant_id=claim.tenant_id,
                app_id=claim.app_id,
                mission_id=claim.mission_id,
            ):
                with agent_run_span(
                    correlation_id=claim.correlation_id,
                    tenant_id=claim.tenant_id,
                    app_id=claim.app_id,
                    mission_id=claim.mission_id,
                ):
                    return await self.runtime.execute(request)

    async def plan(self, claim: WorkerClaim, instructions: str) -> list[ScheduledTask]:
        result = await self._request_plan(claim, instructions, [], self.settings.token_budget)
        plan = parse_plan(json.dumps(result.output or {"tasks": []}))
        return [
            ScheduledTask(
                name=task.name,
                status="pending",
                depends_on=tuple(task.depends_on),
            )
            for task in plan.tasks
        ]

    def next_task(
        self, tasks: list[ScheduledTask], running_exists: bool = False
    ) -> ScheduledTask | None:
        return next_task(tasks, running_exists)

    def verify(self, results: list[VerificationRuleResult]) -> str:
        return aggregate(results)

    # ------------------------------------------------------------------ transitions

    def _require_store(self) -> RunnerStore:
        if self.store is None:
            raise RuntimeError("WorkerRunner has no RunnerStore")
        return self.store

    def _apply(
        self,
        mission: MissionView,
        trigger: Trigger,
        transition_id: str,
        reason: str,
        **guards: Any,
    ) -> MissionView:
        store = self._require_store()
        inputs = GuardInputs(
            now=self._clock(),
            deadline_at=mission.deadline_at,
            cancel_requested=mission.cancel_requested_at is not None,
            **guards,
        )
        record = self._service.apply_transition(
            MissionRecord(
                mission_id=mission.mission_id,
                state=mission.state,
                version=mission.version,
                request_hash=mission.request_hash,
                terminal_hook_failures=mission.terminal_hook_failures,
            ),
            trigger,
            inputs,
        )
        return store.save_transition(mission, record.state, reason, transition_id)

    def _result(self, mission: MissionView, detail: str = "") -> RunResult:
        if mission.state in TERMINAL_STATES:
            return RunResult("terminal", mission.state, detail)
        if mission.state is MissionState.NEEDS_ATTENTION:
            return RunResult("needs_attention", mission.state, detail)
        if mission.state is MissionState.AWAITING_APPROVAL:
            return RunResult("awaiting_approval", mission.state, detail)
        if mission.state is MissionState.VERIFYING:
            return RunResult("verifying", mission.state, detail)
        return RunResult("noop", mission.state, detail)

    # ------------------------------------------------------------------ run

    async def run(self, claim: WorkerClaim) -> RunResult:
        """Run one claimed mission until it ends, waits, stops or loses its lease."""

        store = self._require_store()
        mission_id = _as_uuid(claim.mission_id)
        try:
            mission = store.load_mission(mission_id)
            return await self._drive(claim, mission)
        except StaleLeaseError:
            return RunResult("stale_lease", MissionState.RUNNING, "stale_lease")

    async def _drive(self, claim: WorkerClaim, mission: MissionView) -> RunResult:
        store = self._require_store()
        # R14.12: a Worker never acts on needs_attention. R8.5: awaiting_approval is unchanged.
        if mission.state in TERMINAL_STATES or mission.state in {
            MissionState.NEEDS_ATTENTION,
            MissionState.AWAITING_APPROVAL,
        }:
            return self._result(mission)

        unresolved = store.unresolved_intents(mission.mission_id)
        now = self._clock()
        cancelled = mission.cancel_requested_at is not None

        if mission.state is MissionState.QUEUED:
            if now >= mission.deadline_at:
                mission = self._apply(mission, Trigger.DEADLINE_PASSED, "M19", "deadline_exceeded")
                return self._result(mission)
            if cancelled:
                return self._finish_cancel(mission, unresolved)
            mission = self._apply(mission, Trigger.CLAIM, "M1", "none")

        elif mission.state is MissionState.PLANNING:
            tasks = store.load_tasks(mission.mission_id)
            if tasks:
                # Crash between persisting tasks and M2: accept the stored plan.
                mission = self._apply(
                    mission, Trigger.PLAN_ACCEPTED, "M2", "none", tasks_persisted=True
                )
            else:
                # R8.4: M18 returns it to queued, then the claim plans again.
                mission = self._apply(
                    mission, Trigger.LEASE_EXPIRED, "M18", "none", lease_expired=True
                )
                if now >= mission.deadline_at:
                    mission = self._apply(
                        mission, Trigger.DEADLINE_PASSED, "M19", "deadline_exceeded"
                    )
                    return self._result(mission)
                if cancelled:
                    return self._finish_cancel(mission, unresolved)
                mission = self._apply(mission, Trigger.CLAIM, "M1", "none")

        if mission.state is MissionState.PLANNING:
            mission = await self._plan_mission(claim, mission)
            if mission.state is not MissionState.RUNNING:
                return self._result(mission)

        if mission.state is MissionState.RUNNING:
            return await self._task_loop(claim, mission)
        return self._result(mission)

    async def _plan_mission(self, claim: WorkerClaim, mission: MissionView) -> MissionView:
        store = self._require_store()
        if self.registry is None:
            raise RuntimeError("WorkerRunner needs a ToolRegistry to validate plans")
        config = self.mission_types.get(mission.mission_type)
        allowlist = config.allowlist if config else frozenset()
        names = frozenset(name for name, _ in allowlist)
        lookup = RegistryToolLookup(self.registry)
        blocks = [
            UntrustedBlock(
                block_id="mission_objective",
                kind="other",
                source="mission",
                locator=f"mission:{mission.mission_id}",
                content=mission.objective,
            )
        ]
        failures = 0
        last_reason = "plan_invalid"
        while failures < self.settings.plan_max_attempts:
            if self._clock() >= mission.deadline_at:
                break
            remaining = self.settings.token_budget - store.tokens_used(mission.mission_id)
            if remaining <= 0:
                store.record_event(
                    mission.mission_id, "plan_rejected", {"reason": "budget_exceeded"}
                )
                failures = self.settings.plan_max_attempts
                break
            result = await self._request_plan(claim, PLANNER_INSTRUCTIONS, blocks, remaining)
            store.record_agent_run(mission.mission_id, "mission_planner", result)
            try:
                if result.outcome != "completed" or result.output is None:
                    raise PlanValidationError("plan_invalid")
                plan = validate_plan(
                    parse_plan(json.dumps(result.output)),
                    lookup,
                    names,
                    max_tasks=self.settings.plan_max_tasks,
                    max_depth=self.settings.plan_max_depth,
                )
                self._check_allowlist(plan, allowlist)
            except PlanValidationError as exc:
                failures += 1
                last_reason = exc.reason
                store.record_event(mission.mission_id, "plan_rejected", {"reason": exc.reason})
                continue
            safe = {
                task.name: self._idempotent(task.tool_name, task.tool_version)
                for task in plan.tasks
            }
            store.accept_plan(mission.mission_id, plan, safe)
            return self._apply(mission, Trigger.PLAN_ACCEPTED, "M2", "none", tasks_persisted=True)

        deadline_hit = self._clock() >= mission.deadline_at
        reason = "deadline_exceeded" if deadline_hit else "plan_invalid"
        store.record_event(
            mission.mission_id, "plan_failed", {"reason": reason, "last": last_reason}
        )
        return self._apply(
            mission,
            Trigger.PLAN_REJECTED,
            "M3",
            reason,
            plan_failures=failures,
            plan_max_attempts=self.settings.plan_max_attempts,
        )

    @staticmethod
    def _check_allowlist(plan: Plan, allowlist: frozenset[tuple[str, str]]) -> None:
        for task in plan.tasks:
            if (task.tool_name, task.tool_version) not in allowlist:
                raise PlanValidationError("plan_tool_not_allowed")

    def _idempotent(self, name: str, version: str) -> bool:
        registration = self.registry.resolve(name, version) if self.registry else None
        return bool(registration and registration.idempotent_safe)

    # ------------------------------------------------------------------ task loop

    def _finish_cancel(self, mission: MissionView, unresolved: int) -> RunResult:
        store = self._require_store()
        if unresolved > 0:
            return RunResult("cancel_pending", mission.state, "unresolved_intent")
        store.cancel_pending_tasks(mission.mission_id)
        mission = self._apply(
            mission,
            Trigger.CANCEL_COMPLETE,
            "M13",
            "cancelled_by_user",
            unresolved_intents=0,
        )
        return self._result(mission)

    def _scope(self, claim: WorkerClaim, mission: MissionView, task: TaskRow) -> InvocationScope:
        config = self.mission_types.get(mission.mission_type)
        return InvocationScope(
            tenant_id=mission.tenant_id,
            app_id=mission.app_id,
            mission_id=mission.mission_id,
            task_id=task.task_id,
            agent_run_id=None,
            actor_issuer=SYSTEM_ISSUER,
            actor_subject=claim.worker_id,
            actor_role="system",
            correlation_id=mission.correlation_id,
            allowlist=config.allowlist if config else frozenset(),
            granted_permissions=config.granted_permissions if config else frozenset(),
        )

    async def _resume_running(
        self, claim: WorkerClaim, mission: MissionView, tasks: list[TaskRow]
    ) -> tuple[MissionView, bool]:
        """Apply the R8.3 reclaim rules. Returns (mission, stop)."""

        store = self._require_store()
        for task in tasks:
            if task.status != "running":
                continue
            intent = store.intent_state(task.task_id)
            if intent == "none":
                store.set_task_status(task.task_id, "pending")
                store.record_event(
                    mission.mission_id, "task_reset", {"task": task.name, "reason": "reclaim"}
                )
            elif intent in {"intended", "unresolved"}:
                if intent == "intended":
                    store.mark_intent_unresolved(task.task_id)
                store.set_task_status(task.task_id, "needs_attention")
                mission = self._apply(
                    mission,
                    Trigger.OUTCOME_UNKNOWN,
                    "M9",
                    "unresolved_action",
                    unresolved_intents=max(1, store.unresolved_intents(mission.mission_id)),
                )
                return mission, True
            else:  # receipted: continue at the postcondition read (R13.9)
                if self.executor is None:
                    store.set_task_status(task.task_id, "failed")
                    store.record_event(
                        mission.mission_id,
                        "task_failed",
                        {"task": task.name, "error_code": "action_executor_unavailable"},
                    )
                    continue
                result = await self.executor.resume(self._scope(claim, mission, task), task)
                mission, stop = self._handle_action_result(mission, task, result)
                if stop:
                    return mission, True
        return mission, False

    async def _task_loop(self, claim: WorkerClaim, mission: MissionView) -> RunResult:
        store = self._require_store()
        mission, stop = await self._resume_running(
            claim, mission, store.load_tasks(mission.mission_id)
        )
        if stop:
            return self._result(mission)

        while True:
            if self._should_stop():
                return RunResult("stopped", mission.state, "stop_requested")
            mission = store.load_mission(mission.mission_id)
            if mission.state is not MissionState.RUNNING:
                return self._result(mission)
            unresolved = store.unresolved_intents(mission.mission_id)
            if unresolved > 0:
                mission = self._apply(
                    mission,
                    Trigger.OUTCOME_UNKNOWN,
                    "M9",
                    "unresolved_action",
                    unresolved_intents=unresolved,
                )
                return self._result(mission)
            if mission.cancel_requested_at is not None:
                return self._finish_cancel(mission, unresolved)
            if self._clock() >= mission.deadline_at:
                mission = self._apply(
                    mission,
                    Trigger.EXECUTION_FAILED,
                    "M8",
                    "deadline_exceeded",
                    unresolved_intents=0,
                )
                return self._result(mission)
            if store.tokens_used(mission.mission_id) > self.settings.token_budget:
                mission = self._apply(
                    mission,
                    Trigger.EXECUTION_FAILED,
                    "M8",
                    "budget_exceeded",
                    budget_exceeded=True,
                    unresolved_intents=0,
                )
                return self._result(mission)

            tasks = store.load_tasks(mission.mission_id)
            scheduled = [ScheduledTask(t.name, t.status, t.depends_on) for t in tasks]
            running = any(t.status == "running" for t in tasks)
            chosen = next_task(scheduled, running)
            if chosen is None:
                return await self._conclude(mission, tasks)
            row = next(t for t in tasks if t.name == chosen.name)
            mission, stop = await self._run_task(claim, mission, row)
            if stop:
                return self._result(mission)

    async def _conclude(self, mission: MissionView, tasks: list[TaskRow]) -> RunResult:
        store = self._require_store()
        if any(t.status == "failed" for t in tasks):
            mission = self._apply(
                mission,
                Trigger.EXECUTION_FAILED,
                "M8",
                "task_failed",
                task_exhausted=True,
                unresolved_intents=0,
            )
            return self._result(mission)
        if all(t.status in _FINISHED for t in tasks):
            mission = self._apply(
                mission,
                Trigger.TASKS_FINISHED,
                "M7",
                "none",
                all_tasks_finished=True,
                unresolved_intents=store.unresolved_intents(mission.mission_id),
            )
            return await self._verify_mission(mission)
        # Pending tasks that can never run (dependency cancelled) or a stuck state.
        store.record_event(mission.mission_id, "run_stalled", {})
        return RunResult("noop", mission.state, "stalled")

    async def _verify_mission(self, mission: MissionView) -> RunResult:
        if self.verifier is None:
            return self._result(mission, "no_verifier")
        outcome = await self.verifier.verify(mission)
        if outcome.checks:  # report data (R18.12): ids, flags, results and reasons only
            self._require_store().record_event(
                mission.mission_id,
                "verification_completed",
                {
                    "checks": [
                        {
                            "rule_id": c.rule_id,
                            "required": c.required,
                            "result": c.result,
                            "reason": c.reason,
                            "evidence_ids": [str(e) for e in c.evidence_ids],
                        }
                        for c in outcome.checks
                    ]
                },
            )
        if outcome.any_required_failed:
            reason = "verification_failed"
        elif outcome.every_required_passed:
            reason = "succeeded"
        else:
            reason = "verification_incomplete"
        mission = self._apply(
            mission,
            Trigger.VERIFICATION_DONE,
            "M10" if reason == "succeeded" else "M11" if reason == "verification_failed" else "M12",
            reason,
            every_required_passed=outcome.every_required_passed,
            any_required_failed=outcome.any_required_failed,
            required_check_incomplete=outcome.required_check_incomplete,
        )
        return self._result(mission)

    async def _run_task(
        self, claim: WorkerClaim, mission: MissionView, task: TaskRow
    ) -> tuple[MissionView, bool]:
        store = self._require_store()
        registration = (
            self.registry.resolve(task.tool_name, task.tool_version) if self.registry else None
        )
        attempt = store.start_task(task.task_id)
        store.record_event(
            mission.mission_id,
            "task_started",
            {"task": task.name, "attempt": attempt},
        )
        scope = self._scope(claim, mission, task)

        if registration is None:
            return self._task_failed(mission, task, attempt, "tool_not_permitted", False)
        if ToolRegistry.is_write_capable(registration):
            if self.executor is None:
                return self._task_failed(
                    mission, task, attempt, "action_executor_unavailable", False
                )
            action = await self.executor.execute(scope, task)
            return self._handle_action_result(mission, task, action, attempt)
        if self.invoker is None:
            return self._task_failed(mission, task, attempt, "invoker_unavailable", False)
        call = await self.invoker.call(scope, task.tool_name, task.tool_version, task.input)
        if call.status == "completed":
            store.set_task_status(
                task.task_id, "succeeded", f"tool_invocation:{call.invocation_id}"
            )
            return mission, False
        if call.error_code == "tool_policy_denied":
            store.set_task_status(task.task_id, "failed")
            mission = self._apply(
                mission,
                Trigger.EXECUTION_FAILED,
                "M8",
                "policy_denied_at_execution",
                policy_denied_at_execution=True,
                unresolved_intents=0,
            )
            return mission, True
        retryable = call.status == "failed"
        return self._task_failed(
            mission, task, attempt, call.error_code or "tool_failed", retryable
        )

    def _task_failed(
        self,
        mission: MissionView,
        task: TaskRow,
        attempt: int,
        error_code: str,
        retryable: bool,
        provider_call_made: bool = False,
    ) -> tuple[MissionView, bool]:
        store = self._require_store()
        if retryable and retry_decision(
            attempt,
            self.settings.task_max_attempts,
            task.idempotent_safe,
            provider_call_made,
        ):
            store.set_task_status(task.task_id, "pending")
            store.record_event(
                mission.mission_id,
                "task_retry",
                {"task": task.name, "attempt": attempt, "error_code": error_code},
            )
            return mission, False
        store.set_task_status(task.task_id, "failed")
        store.record_event(
            mission.mission_id,
            "task_failed",
            {"task": task.name, "attempt": attempt, "error_code": error_code},
        )
        tasks = store.load_tasks(mission.mission_id)
        closure = skip_closure(
            [ScheduledTask(t.name, t.status, t.depends_on) for t in tasks], task.name
        )
        for other in tasks:
            if other.name in closure and other.name != task.name and other.status == "pending":
                store.set_task_status(other.task_id, "skipped")
        return mission, False

    def _handle_action_result(
        self,
        mission: MissionView,
        task: TaskRow,
        result: ActionResult,
        attempt: int | None = None,
    ) -> tuple[MissionView, bool]:
        store = self._require_store()
        attempts = attempt if attempt is not None else task.attempt_count
        if result.status == "completed":
            store.set_task_status(task.task_id, "succeeded", result.output_ref)
            return mission, False
        if result.status == "awaiting_approval":
            store.set_task_status(task.task_id, "awaiting_approval")
            mission = self._apply(
                mission,
                Trigger.APPROVAL_REQUESTED,
                "M4",
                "none",
                pending_approvals=1,
            )
            return mission, True
        if result.status == "unresolved":
            store.set_task_status(task.task_id, "needs_attention")
            mission = self._apply(
                mission,
                Trigger.OUTCOME_UNKNOWN,
                "M9",
                "unresolved_action",
                unresolved_intents=max(1, store.unresolved_intents(mission.mission_id)),
            )
            return mission, True
        if result.status == "policy_denied":
            store.set_task_status(task.task_id, "failed")
            mission = self._apply(
                mission,
                Trigger.EXECUTION_FAILED,
                "M8",
                "policy_denied_at_execution",
                policy_denied_at_execution=True,
                unresolved_intents=0,
            )
            return mission, True
        return self._task_failed(
            mission,
            task,
            attempts,
            result.error_code or "action_failed",
            True,
            result.provider_call_made,
        )

    # ------------------------------------------------------------------ housekeeping

    def housekeeping(self) -> list[tuple[str, str]]:
        """Apply time-driven transitions once. Returns ``(mission_id, transition_id)`` pairs.

        Never touches ``needs_attention`` or a terminal mission (R14.12).
        """

        store = self._require_store()
        applied: list[tuple[str, str]] = []
        for item in store.due_for_housekeeping():
            mission = item.mission
            if mission.state in TERMINAL_STATES or mission.state is MissionState.NEEDS_ATTENTION:
                continue
            try:
                transition_id = self._housekeep_one(item)
            except (InvalidTransitionError, StaleLeaseError):
                continue
            if transition_id:
                applied.append((str(mission.mission_id), transition_id))
        return applied

    def _housekeep_one(self, item: HousekeepingItem) -> str | None:
        store = self._require_store()
        mission = item.mission
        now = self._clock()
        past_deadline = now >= mission.deadline_at
        unresolved = item.unresolved_intents

        if mission.state is MissionState.RUNNING and unresolved > 0:
            grace_over = mission.cancel_requested_at is not None and now >= (
                mission.cancel_requested_at + timedelta(seconds=self.settings.cancel_grace_seconds)
            )
            if past_deadline:
                self._apply(
                    mission,
                    Trigger.OUTCOME_UNKNOWN,
                    "M9",
                    "unresolved_action",
                    unresolved_intents=unresolved,
                )
                return "M9"
            if grace_over:
                self._apply(
                    mission,
                    Trigger.OUTCOME_UNKNOWN,
                    "M9",
                    "cancel_with_unresolved_action",
                    unresolved_intents=unresolved,
                )
                return "M9"
            return None

        if mission.state is MissionState.AWAITING_APPROVAL:
            if item.approval_expired:
                store.expire_pending_approvals(mission.mission_id)
                self._apply(
                    mission,
                    Trigger.APPROVAL_FAILED,
                    "M6",
                    "approval_expired",
                    approval_status="expired",
                )
                return "M6"
            if past_deadline and unresolved == 0:
                self._apply(mission, Trigger.APPROVAL_FAILED, "M6", "deadline_exceeded")
                return "M6"
            return None

        if not past_deadline:
            return None
        if mission.state is MissionState.QUEUED:
            self._apply(mission, Trigger.DEADLINE_PASSED, "M19", "deadline_exceeded")
            return "M19"
        if mission.state is MissionState.PLANNING:
            self._apply(
                mission,
                Trigger.PLAN_REJECTED,
                "M3",
                "deadline_exceeded",
                plan_max_attempts=self.settings.plan_max_attempts,
            )
            return "M3"
        if mission.state is MissionState.RUNNING:
            self._apply(
                mission,
                Trigger.EXECUTION_FAILED,
                "M8",
                "deadline_exceeded",
                unresolved_intents=0,
            )
            return "M8"
        return None
