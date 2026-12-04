"""Per-claim assembly of the runner (R27.9) and the housekeeping pass.

``SqlRunnerAssembler.for_claim`` creates exactly one ``DispatchFencedTxProvider`` and gives that
object to the ``ToolInvoker``, to the ``ToolBroker`` dependency bundle and to the ``WorkerRunner``.
The ``ActionExecutor`` (task 8.1) is optional here: without one, write-capable tasks fail with
``action_executor_unavailable`` and nothing is executed. When one is given it is both the runner's
``ActionExecutorPort`` and, through ``InvokerActionDelegate``, the invoker's ``ActionDelegate``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from agent_runtime.runtime import AgentRuntime
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.repositories.runner_store import (
    housekeeping_runner_store,
    leased_runner_store,
)
from mission_core.services.action_executor import ActionExecutor, InvokerActionDelegate
from mission_core.services.fenced_tx import DispatchFencedTxProvider
from mission_core.services.runner_ports import (
    ActionExecutorPort,
    MissionTypeConfig,
    RunnerSettings,
    VerifierPort,
)
from mission_core.services.tool_invoker import (
    InvocationSink,
    PolicyDecider,
    ToolEventSink,
    ToolInvoker,
)
from mission_core.services.worker_runner import WorkerRunner
from platform_core.db import AppEngines
from sqlalchemy import Engine
from zogo_observability import Redactor

from zogo_worker.poller import ClaimRunner, ToolBrokerDeps


@dataclass(frozen=True)
class SharedServices:
    """Process-wide collaborators. The ``*_for`` callables are built once per claim."""

    registry: ToolRegistry
    mission_types: dict[str, MissionTypeConfig]
    runner_settings: RunnerSettings
    housekeeping_runtime: AgentRuntime
    runtime_for: Callable[[ToolBrokerDeps], AgentRuntime]
    invocations_for: Callable[[Engine, DispatchClaim], InvocationSink]
    events_for: Callable[[Engine, DispatchClaim], ToolEventSink]
    policy_for: Callable[[Engine, DispatchClaim], PolicyDecider]
    executor_for: (
        Callable[[Engine, DispatchClaim, DispatchFencedTxProvider], ActionExecutorPort] | None
    ) = None
    verifier: VerifierPort | None = None
    # Per claim, lease-fenced; takes precedence over ``verifier`` (task 11.4).
    verifier_for: Callable[[Engine, DispatchClaim], VerifierPort] | None = None
    redactor: Redactor | None = None


class SqlRunnerAssembler:
    def __init__(self, engines: AppEngines, services: SharedServices, owner: str) -> None:
        self._engines = engines
        self._services = services
        self._owner = owner

    def for_claim(self, claim: DispatchClaim, should_stop: Callable[[], bool]) -> ClaimRunner:
        s = self._services
        engine = self._engines.for_app(claim.app_id)
        tenant_id = UUID(claim.tenant_id)
        fenced = DispatchFencedTxProvider(engine, tenant_id, claim.app_id, claim)  # the one
        store = leased_runner_store(
            engine, tenant_id, claim.app_id, claim, redactor=s.redactor, actor_subject=self._owner
        )
        invocations = s.invocations_for(engine, claim)
        events = s.events_for(engine, claim)
        policy = s.policy_for(engine, claim)
        executor = s.executor_for(engine, claim, fenced) if s.executor_for else None
        delegate = InvokerActionDelegate(executor) if isinstance(executor, ActionExecutor) else None
        invoker = ToolInvoker(
            s.registry,
            invocations,
            events,
            policy,
            fenced,
            redactor=s.redactor,
            write_delegate=delegate,
        )
        deps = ToolBrokerDeps(
            registry=s.registry,
            fenced=fenced,
            policy=policy,
            invocations=invocations,
            events=events,
            redactor=s.redactor,
        )
        runner = WorkerRunner(
            s.runtime_for(deps),
            deps,
            store=store,
            registry=s.registry,
            invoker=invoker,
            executor=executor,
            verifier=s.verifier_for(engine, claim) if s.verifier_for else s.verifier,
            fenced=fenced,
            mission_types=s.mission_types,
            settings=s.runner_settings,
            should_stop=should_stop,
        )
        return ClaimRunner(runner=runner, store=store, fenced=fenced, broker_deps=deps)

    def housekeep(self, tenant_id: UUID, app_id: str) -> int:
        s = self._services
        store = housekeeping_runner_store(
            self._engines.for_app(app_id),
            tenant_id,
            app_id,
            redactor=s.redactor,
            actor_subject=self._owner,
        )
        runner = WorkerRunner(
            s.housekeeping_runtime,
            None,
            store=store,
            registry=s.registry,
            mission_types=s.mission_types,
            settings=s.runner_settings,
        )
        return len(runner.housekeeping())
