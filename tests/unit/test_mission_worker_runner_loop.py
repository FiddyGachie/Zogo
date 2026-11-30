"""WorkerRunner planning, task loop, resume and housekeeping with in-memory fakes (6.3).

No database is used. ``MemoryStore`` implements ``RunnerStore``; the real ``ToolRegistry``,
``ToolInvoker``, ``MissionService`` transition table and ``FakeRuntime`` run unmodified.
DB-backed runner tests live in tests/integration and are run by the user.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from agent_runtime.runtime import FakeRuntime
from agent_runtime.schemas.request_result import AgentResult
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.models import (
    MissionState,
    PolicyDecision,
    Sensitivity,
    StaleLeaseError,
    ToolRegistration,
)
from mission_core.domain.plan import Plan
from mission_core.registry.tools import ToolRegistry
from mission_core.services.runner_ports import (
    ActionResult,
    HousekeepingItem,
    IntentState,
    MissionTypeConfig,
    MissionView,
    RunnerSettings,
    TaskRow,
    VerificationOutcome,
)
from mission_core.services.tool_invoker import ToolInvoker
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner
from model_gateway.interfaces import Usage

NOW = datetime(2030, 1, 1, tzinfo=UTC)
TENANT = uuid4()
APP = "cloud"
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"q": {"type": "string"}},
    "required": ["q"],
    "additionalProperties": False,
}
OUT: dict[str, object] = {"type": "object"}
ALLOW = frozenset({("cloud_repo_read", "1"), ("cloud_issue_create", "1")})
CONFIG = MissionTypeConfig(ALLOW, frozenset({"cloud.read", "cloud.write"}))


class MemoryStore:
    def __init__(self, mission: MissionView) -> None:
        self.mission = mission
        self.tasks: dict[UUID, TaskRow] = {}
        self.events: list[tuple[str, dict[str, object]]] = []
        self.transitions: list[tuple[str, str, str]] = []
        self.tokens = 0
        self.intents: dict[UUID, IntentState] = {}
        self.unresolved = 0
        self.expired_calls = 0
        self.stale = False
        self.due: list[HousekeepingItem] = []

    def _check(self) -> None:
        if self.stale:
            raise StaleLeaseError("stale")

    def load_mission(self, mission_id: UUID) -> MissionView:
        self._check()
        return self.mission

    def load_tasks(self, mission_id: UUID) -> list[TaskRow]:
        return list(self.tasks.values())

    def tokens_used(self, mission_id: UUID) -> int:
        return self.tokens

    def unresolved_intents(self, mission_id: UUID) -> int:
        return self.unresolved

    def intent_state(self, task_id: UUID) -> IntentState:
        return self.intents.get(task_id, "none")

    def mark_intent_unresolved(self, task_id: UUID) -> None:
        self.intents[task_id] = "unresolved"
        self.unresolved += 1

    def save_transition(
        self, mission: MissionView, to_state: MissionState, reason: str, transition_id: str
    ) -> MissionView:
        self._check()
        assert mission.version == self.mission.version
        self.mission = replace(mission, state=to_state, version=mission.version + 1)
        self.transitions.append((transition_id, to_state.value, reason))
        return self.mission

    def accept_plan(self, mission_id: UUID, plan: Plan, idempotent_safe: dict[str, bool]) -> None:
        for task in plan.tasks:
            row = TaskRow(
                task_id=uuid4(),
                name=task.name,
                status="pending",
                tool_name=task.tool_name,
                tool_version=task.tool_version,
                input=dict(task.input),
                depends_on=tuple(task.depends_on),
                idempotent_safe=idempotent_safe[task.name],
            )
            self.tasks[row.task_id] = row

    def record_event(self, mission_id: UUID, event_type: str, payload: dict[str, object]) -> None:
        self.events.append((event_type, payload))

    def record_agent_run(self, mission_id: UUID, agent_name: str, result: AgentResult) -> None:
        self.tokens += result.usage.tokens_in + result.usage.tokens_out

    def start_task(self, task_id: UUID) -> int:
        task = self.tasks[task_id]
        self.tasks[task_id] = replace(task, status="running", attempt_count=task.attempt_count + 1)
        return task.attempt_count + 1

    def set_task_status(self, task_id: UUID, status: str, output_ref: str | None = None) -> None:
        self.tasks[task_id] = replace(self.tasks[task_id], status=status)

    def cancel_pending_tasks(self, mission_id: UUID) -> int:
        count = 0
        for task_id, task in list(self.tasks.items()):
            if task.status == "pending":
                self.tasks[task_id] = replace(task, status="cancelled")
                count += 1
        return count

    def expire_pending_approvals(self, mission_id: UUID) -> int:
        self.expired_calls += 1
        return 1

    def due_for_housekeeping(self, limit: int = 100) -> list[HousekeepingItem]:
        return self.due

    def types(self) -> list[str]:
        return [name for name, _ in self.events]

    def by_name(self, name: str) -> TaskRow:
        return next(t for t in self.tasks.values() if t.name == name)


class Adapter:
    name = "cloud_repo_read"
    version = "1"
    permissions = frozenset({"cloud.read"})

    def __init__(self, fail_times: int = 0) -> None:
        self.calls = 0
        self.fail_times = fail_times

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return "repo", "read"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("boom")
        return ToolResult(
            outcome=ToolOutcome.COMPLETED, provider_call_made=False, output={"ok": True}
        )


class Sink:
    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        pass

    def append(
        self, mission_id: UUID, event_type: str, correlation_id: str, payload: dict[str, object]
    ) -> None:
        pass


class Policy:
    def __init__(self, decision: str = "allow") -> None:
        self.decision = decision

    def decide(self, context: Any, sensitivity: Any, approval_mandatory: bool) -> PolicyDecision:
        return PolicyDecision(
            decision=self.decision,  # type: ignore[arg-type]
            reason_code="t",
            policy_version=1,
        )


class Fenced:
    def for_registration(self, registration: object) -> object | None:
        return None


class Executor:
    def __init__(self, status: str = "completed") -> None:
        self.status = status
        self.executed: list[str] = []
        self.resumed: list[str] = []

    async def execute(self, scope: Any, task: TaskRow) -> ActionResult:
        self.executed.append(task.name)
        return ActionResult(self.status)  # type: ignore[arg-type]

    async def resume(self, scope: Any, task: TaskRow) -> ActionResult:
        self.resumed.append(task.name)
        return ActionResult("completed")


class Verifier:
    def __init__(self, outcome: VerificationOutcome) -> None:
        self.outcome = outcome
        self.calls = 0

    async def verify(self, mission: MissionView) -> VerificationOutcome:
        self.calls += 1
        return self.outcome


def _registry(adapter: Adapter) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolRegistration(
            name="cloud_repo_read",
            version="1",
            input_schema=SCHEMA,
            output_schema=OUT,
            permissions=frozenset({"cloud.read"}),
            sensitivity=Sensitivity.READ,
            idempotent_safe=True,
            description="read",
        ),
        adapter,
    )
    write_adapter = Adapter()
    write_adapter.name = "cloud_issue_create"
    registry.register(
        ToolRegistration(
            name="cloud_issue_create",
            version="1",
            input_schema=SCHEMA,
            output_schema=OUT,
            permissions=frozenset({"cloud.write"}),
            sensitivity=Sensitivity.WRITE,
            idempotent_safe=False,
            description="write",
        ),
        write_adapter,
    )
    return registry


def _mission(state: MissionState = MissionState.QUEUED, **kw: Any) -> MissionView:
    fields: dict[str, Any] = {
        "mission_id": uuid4(),
        "tenant_id": TENANT,
        "app_id": APP,
        "mission_type": "t",
        "objective": "check repo",
        "state": state,
        "version": 1,
        "deadline_at": NOW + timedelta(hours=1),
        "correlation_id": "corr",
    }
    fields.update(kw)
    return MissionView(**fields)


def _plan(*tasks: tuple[str, str, list[str]]) -> AgentResult:
    return _result(
        {
            "tasks": [
                {
                    "name": name,
                    "tool_name": tool,
                    "tool_version": "1",
                    "input": {"q": "x"},
                    "depends_on": deps,
                }
                for name, tool, deps in tasks
            ]
        }
    )


def _result(
    output: dict[str, object] | None, tokens: int = 0, outcome: str = "completed"
) -> AgentResult:
    return AgentResult(
        run_id=uuid4(),
        outcome=outcome,  # type: ignore[arg-type]
        output=output,
        usage=Usage(tokens_in=tokens, tokens_out=0, cost_micro_usd=0, usage_source="estimated"),
        steps=0,
        tool_calls=0,
        repair_attempts=0,
        model_profile_used="fake",
    )


class Rig:
    def __init__(
        self,
        state: MissionState = MissionState.QUEUED,
        results: list[AgentResult] | None = None,
        executor: Executor | None = None,
        verifier: Verifier | None = None,
        adapter: Adapter | None = None,
        settings: RunnerSettings | None = None,
        **mission_kw: Any,
    ) -> None:
        self.adapter = adapter or Adapter()
        self.registry = _registry(self.adapter)
        self.store = MemoryStore(_mission(state, **mission_kw))
        self.runtime = FakeRuntime(results or [])
        fenced = Fenced()
        sink = Sink()
        self.invoker = ToolInvoker(self.registry, sink, sink, Policy(), fenced)
        self.executor = executor
        self.runner = WorkerRunner(
            self.runtime,
            object(),
            store=self.store,
            registry=self.registry,
            invoker=self.invoker,
            executor=executor,
            verifier=verifier,
            fenced=fenced,
            mission_types={"t": CONFIG},
            settings=settings or RunnerSettings(),
            clock=lambda: NOW,
        )
        self.claim = WorkerClaim(str(TENANT), APP, str(self.store.mission.mission_id), "d", "corr")

    def run(self) -> Any:
        return asyncio.run(self.runner.run(self.claim))


# ---- planning ---------------------------------------------------------------------------


def test_plan_accepted_runs_tasks_in_order_and_reaches_verifying() -> None:
    rig = Rig(results=[_plan(("a", "cloud_repo_read", []), ("b", "cloud_repo_read", ["a"]))])
    result = rig.run()
    assert result.state is MissionState.VERIFYING
    assert [t[0] for t in rig.store.transitions] == ["M1", "M2", "M7"]
    assert {t.status for t in rig.store.tasks.values()} == {"succeeded"}
    assert rig.adapter.calls == 2
    request = rig.runtime.inputs[0]
    assert "check repo" not in str(request.input)
    assert request.untrusted_blocks[0].content == "check repo"


def test_verifier_passed_reaches_succeeded_and_failed_reaches_failed() -> None:
    passed = Rig(
        results=[_plan(("a", "cloud_repo_read", []))],
        verifier=Verifier(VerificationOutcome(every_required_passed=True)),
    )
    assert passed.run().state is MissionState.SUCCEEDED
    failed = Rig(
        results=[_plan(("a", "cloud_repo_read", []))],
        verifier=Verifier(VerificationOutcome(any_required_failed=True)),
    )
    assert failed.run().state is MissionState.FAILED
    incomplete = Rig(
        results=[_plan(("a", "cloud_repo_read", []))],
        verifier=Verifier(VerificationOutcome(required_check_incomplete=True)),
    )
    assert incomplete.run().state is MissionState.NEEDS_ATTENTION


def test_plan_rejected_twice_fails_with_m3_and_persists_no_task() -> None:
    bad = _plan(("a", "unknown_tool", []))
    rig = Rig(results=[bad, bad])
    result = rig.run()
    assert result.state is MissionState.FAILED
    assert rig.store.transitions[-1] == ("M3", "failed", "plan_invalid")
    assert rig.store.tasks == {}
    assert rig.store.types().count("plan_rejected") == 2
    assert len(rig.runtime.inputs) == 2


def test_second_plan_attempt_can_be_accepted() -> None:
    rig = Rig(results=[_plan(("a", "unknown_tool", [])), _plan(("a", "cloud_repo_read", []))])
    assert rig.run().state is MissionState.VERIFYING
    assert rig.store.types().count("plan_rejected") == 1
    assert len(rig.store.tasks) == 1


def test_plan_tool_outside_mission_allowlist_is_rejected() -> None:
    rig = Rig(results=[_plan(("a", "cloud_repo_read", []))] * 2)
    rig.runner.mission_types = {"t": MissionTypeConfig(frozenset(), frozenset())}
    assert rig.run().state is MissionState.FAILED
    assert rig.store.tasks == {}


def test_model_output_claiming_state_never_changes_mission_state() -> None:
    rig = Rig(results=[_result({"state": "succeeded", "tasks": []})] * 2)
    result = rig.run()
    assert result.state is MissionState.FAILED
    assert rig.store.mission.state is not MissionState.SUCCEEDED


def test_failed_agent_run_counts_as_rejected_attempt() -> None:
    rig = Rig(results=[_result(None, outcome="timeout")] * 2)
    assert rig.run().state is MissionState.FAILED


def test_token_budget_exhausted_before_planning_makes_no_agent_call() -> None:
    rig = Rig(settings=RunnerSettings(token_budget=1000))
    rig.store.tokens = 1000
    assert rig.run().state is MissionState.FAILED
    assert rig.runtime.inputs == []


# ---- task loop --------------------------------------------------------------------------


def test_read_tool_failure_retries_then_succeeds() -> None:
    rig = Rig(results=[_plan(("a", "cloud_repo_read", []))], adapter=Adapter(fail_times=1))
    assert rig.run().state is MissionState.VERIFYING
    assert rig.store.by_name("a").attempt_count == 2
    assert "task_retry" in rig.store.types()


def test_read_tool_exhausted_attempts_fail_mission_and_skip_dependents() -> None:
    rig = Rig(
        results=[_plan(("a", "cloud_repo_read", []), ("b", "cloud_repo_read", ["a"]))],
        adapter=Adapter(fail_times=99),
    )
    result = rig.run()
    assert result.state is MissionState.FAILED
    assert rig.store.transitions[-1] == ("M8", "failed", "task_failed")
    assert rig.store.by_name("a").attempt_count == 3
    assert rig.store.by_name("b").status == "skipped"


def test_write_task_without_executor_fails_closed() -> None:
    rig = Rig(results=[_plan(("w", "cloud_issue_create", []))])
    assert rig.run().state is MissionState.FAILED
    assert rig.store.by_name("w").status == "failed"


def test_write_task_goes_to_executor_never_to_invoker_adapter() -> None:
    executor = Executor("completed")
    rig = Rig(results=[_plan(("w", "cloud_issue_create", []))], executor=executor)
    assert rig.run().state is MissionState.VERIFYING
    assert executor.executed == ["w"]


def test_write_task_awaiting_approval_applies_m4_and_stops() -> None:
    rig = Rig(
        results=[_plan(("w", "cloud_issue_create", []))], executor=Executor("awaiting_approval")
    )
    result = rig.run()
    assert result.outcome == "awaiting_approval"
    assert rig.store.transitions[-1][0] == "M4"
    assert rig.store.by_name("w").status == "awaiting_approval"


def test_policy_denied_at_execution_applies_m8() -> None:
    rig = Rig(results=[_plan(("w", "cloud_issue_create", []))], executor=Executor("policy_denied"))
    rig.run()
    assert rig.store.transitions[-1] == ("M8", "failed", "policy_denied_at_execution")


def test_token_budget_exceeded_in_loop_stops_with_m8_and_no_tool_call() -> None:
    rig = Rig(state=MissionState.RUNNING)
    rig.store.tokens = 200001
    rig.store.accept_plan(
        rig.store.mission.mission_id,
        Plan.model_validate(
            {
                "tasks": [
                    {
                        "name": "a",
                        "tool_name": "cloud_repo_read",
                        "tool_version": "1",
                        "input": {"q": "x"},
                    }
                ]
            }
        ),
        {"a": True},
    )
    rig.run()
    assert rig.store.transitions[-1] == ("M8", "failed", "budget_exceeded")
    assert rig.adapter.calls == 0


def test_cancel_requested_cancels_pending_tasks_with_m13() -> None:
    rig = Rig(state=MissionState.RUNNING, cancel_requested_at=NOW)
    rig.store.accept_plan(
        rig.store.mission.mission_id,
        Plan.model_validate(
            {
                "tasks": [
                    {
                        "name": "a",
                        "tool_name": "cloud_repo_read",
                        "tool_version": "1",
                        "input": {"q": "x"},
                    }
                ]
            }
        ),
        {"a": True},
    )
    assert rig.run().state is MissionState.CANCELLED
    assert rig.store.by_name("a").status == "cancelled"
    assert rig.adapter.calls == 0


def test_stop_requested_between_tasks_returns_stopped() -> None:
    rig = Rig(results=[_plan(("a", "cloud_repo_read", []), ("b", "cloud_repo_read", ["a"]))])
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    rig.runner._should_stop = stop
    assert rig.run().outcome == "stopped"
    assert rig.adapter.calls == 1


def test_stale_lease_abandons_mission() -> None:
    rig = Rig()
    rig.store.stale = True
    assert rig.run().outcome == "stale_lease"
    assert rig.store.transitions == []


def test_runner_rejects_invoker_with_different_fenced_provider() -> None:
    rig = Rig()
    try:
        WorkerRunner(rig.runtime, object(), invoker=rig.invoker, fenced=Fenced())
    except ValueError:
        return
    raise AssertionError("expected ValueError")


# ---- resume -----------------------------------------------------------------------------


def _running_with_tasks(rig: Rig, first: str, second: str) -> tuple[TaskRow, TaskRow]:
    plan = Plan.model_validate(
        {
            "tasks": [
                {
                    "name": "a",
                    "tool_name": "cloud_repo_read",
                    "tool_version": "1",
                    "input": {"q": "x"},
                },
                {
                    "name": "b",
                    "tool_name": "cloud_repo_read",
                    "tool_version": "1",
                    "input": {"q": "x"},
                    "depends_on": ["a"],
                },
            ]
        }
    )
    rig.store.accept_plan(rig.store.mission.mission_id, plan, {"a": True, "b": True})
    a, b = rig.store.by_name("a"), rig.store.by_name("b")
    rig.store.tasks[a.task_id] = replace(a, status=first, attempt_count=1)
    rig.store.tasks[b.task_id] = replace(
        b, status=second, attempt_count=1 if second == "running" else 0
    )
    return rig.store.by_name("a"), rig.store.by_name("b")


def test_resume_does_not_re_execute_succeeded_task_and_resets_running_one() -> None:
    rig = Rig(state=MissionState.RUNNING)
    _running_with_tasks(rig, "succeeded", "running")
    assert rig.run().state is MissionState.VERIFYING
    assert rig.adapter.calls == 1
    assert rig.store.by_name("a").attempt_count == 1
    assert rig.store.by_name("b").attempt_count == 2
    assert "task_reset" in rig.store.types()


def test_resume_with_intended_intent_marks_unresolved_and_applies_m9() -> None:
    rig = Rig(state=MissionState.RUNNING, executor=Executor())
    _, b = _running_with_tasks(rig, "succeeded", "running")
    rig.store.intents[b.task_id] = "intended"
    result = rig.run()
    assert result.state is MissionState.NEEDS_ATTENTION
    assert rig.store.transitions[-1][0] == "M9"
    assert rig.store.by_name("b").status == "needs_attention"
    assert rig.store.intents[b.task_id] == "unresolved"
    assert rig.adapter.calls == 0


def test_resume_with_receipt_continues_via_executor_resume() -> None:
    executor = Executor()
    rig = Rig(state=MissionState.RUNNING, executor=executor)
    _, b = _running_with_tasks(rig, "succeeded", "running")
    rig.store.intents[b.task_id] = "receipted"
    assert rig.run().state is MissionState.VERIFYING
    assert executor.resumed == ["b"]
    assert rig.adapter.calls == 0


def test_reclaim_in_planning_applies_m18_then_plans_again() -> None:
    rig = Rig(state=MissionState.PLANNING, results=[_plan(("a", "cloud_repo_read", []))])
    assert rig.run().state is MissionState.VERIFYING
    assert [t[0] for t in rig.store.transitions[:3]] == ["M18", "M1", "M2"]


def test_reclaim_in_awaiting_approval_changes_nothing() -> None:
    rig = Rig(state=MissionState.AWAITING_APPROVAL)
    assert rig.run().outcome == "awaiting_approval"
    assert rig.store.transitions == []


def test_runner_never_acts_on_needs_attention() -> None:
    rig = Rig(state=MissionState.NEEDS_ATTENTION)
    assert rig.run().outcome == "needs_attention"
    assert rig.store.transitions == []
    assert rig.runtime.inputs == []


# ---- housekeeping -----------------------------------------------------------------------


def _due(state: MissionState, **kw: Any) -> tuple[Rig, HousekeepingItem]:
    mission_kw = {k: v for k, v in kw.items() if k in {"deadline_at", "cancel_requested_at"}}
    rig = Rig(state=state, **mission_kw)
    item = HousekeepingItem(
        rig.store.mission,
        unresolved_intents=kw.get("unresolved", 0),
        approval_expired=kw.get("expired", False),
    )
    rig.store.due = [item]
    return rig, item


PAST = NOW - timedelta(seconds=1)


def test_housekeeping_deadline_per_state() -> None:
    expected = {
        MissionState.QUEUED: "M19",
        MissionState.PLANNING: "M3",
        MissionState.RUNNING: "M8",
        MissionState.AWAITING_APPROVAL: "M6",
    }
    for state, transition_id in expected.items():
        rig, _ = _due(state, deadline_at=PAST)
        assert rig.runner.housekeeping() == [(str(rig.store.mission.mission_id), transition_id)]
        assert rig.store.mission.state is MissionState.FAILED
        assert rig.store.transitions[-1][2] == "deadline_exceeded"


def test_housekeeping_deadline_with_unresolved_intent_applies_m9() -> None:
    rig, _ = _due(MissionState.RUNNING, deadline_at=PAST, unresolved=1)
    rig.runner.housekeeping()
    assert rig.store.transitions[-1][0] == "M9"
    assert rig.store.mission.state is MissionState.NEEDS_ATTENTION


def test_housekeeping_approval_expiry_applies_m6() -> None:
    rig, _ = _due(MissionState.AWAITING_APPROVAL, expired=True)
    rig.runner.housekeeping()
    assert rig.store.expired_calls == 1
    assert rig.store.transitions[-1] == ("M6", "failed", "approval_expired")


def test_housekeeping_cancel_grace_applies_m9_only_after_grace() -> None:
    inside, _ = _due(
        MissionState.RUNNING, cancel_requested_at=NOW - timedelta(seconds=10), unresolved=1
    )
    assert inside.runner.housekeeping() == []
    over, _ = _due(
        MissionState.RUNNING, cancel_requested_at=NOW - timedelta(seconds=121), unresolved=1
    )
    over.runner.housekeeping()
    assert over.store.transitions[-1] == ("M9", "needs_attention", "cancel_with_unresolved_action")


def test_housekeeping_never_leaves_needs_attention_or_terminal() -> None:
    for state in (MissionState.NEEDS_ATTENTION, MissionState.SUCCEEDED, MissionState.FAILED):
        rig, _ = _due(state, deadline_at=PAST)
        assert rig.runner.housekeeping() == []
        assert rig.store.transitions == []


def test_housekeeping_does_nothing_before_deadline() -> None:
    rig, _ = _due(MissionState.RUNNING)
    assert rig.runner.housekeeping() == []
