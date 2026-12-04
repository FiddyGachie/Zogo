"""Production wiring of the mission worker (task 6.4).

``default_assembler_factory`` builds a ``SqlRunnerAssembler`` whose per-claim collaborators are all
lease-fenced: the tool invocation, event and policy decision sinks open their transactions through
``FencedTx`` of the claimed Dispatch_Record, so a reclaimed worker raises ``StaleLeaseError`` and
writes nothing. The ``ActionExecutor`` is the runner's ``ActionExecutorPort`` and, through
``InvokerActionDelegate``, the ``ToolInvoker``'s ``ActionDelegate``.

The composition root registers no tool, mission type, provider adapter or model gateway yet, so the
defaults are empty and the agent runtime fails closed: a claim that needs the model raises, keeps
its lease and is reclaimed under the attempt limit. Domains pass their own registry, mission
types, providers and runtime to ``build_shared_services``.
"""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from uuid import UUID

from agent_runtime.runtime import AgentRuntime
from agent_runtime.schemas.request_result import AgentRequest, AgentResult
from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.action_store import SYSTEM_ISSUER, leased_action_store
from mission_core.repositories.dispatch import DispatchClaim
from mission_core.repositories.mission_entities import (
    ActorIdentity,
    MissionEventStore,
    ToolInvocationRepository,
)
from mission_core.repositories.verification_store import leased_verification_store
from mission_core.services.action_executor import ActionExecutor, ProviderAdapter
from mission_core.services.fenced_tx import DispatchFencedTxProvider, FencedTx
from mission_core.services.runner_ports import (
    ActionExecutorPort,
    MissionTypeConfig,
    RunnerSettings,
)
from mission_core.services.verification_engine import VerificationService, Verifier
from mission_core.settings import MissionSettings
from platform_core.db import AppEngines
from policy.repositories import SqlPolicyDecisionSink, SqlPolicyRuleSource
from policy.service import PolicyService
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from zogo_worker.assembler import SharedServices, SqlRunnerAssembler
from zogo_worker.poller import RunnerAssembler, ToolBrokerDeps

TxOpener = Callable[[], AbstractContextManager[Session]]
ProviderMap = Mapping[tuple[str, str], ProviderAdapter]


class UnconfiguredRuntime:
    """Agent runtime used until a domain supplies one. Fails closed: it never invents a plan."""

    async def execute(self, request: AgentRequest) -> AgentResult:
        raise RuntimeError("agent_runtime_unconfigured")


def leased_opener(engine: Engine, tenant_id: UUID, app_id: str, claim: DispatchClaim) -> TxOpener:
    """One lease-fenced, tenant and app scoped transaction per call, for the claimed dispatch."""

    @contextmanager
    def opener() -> Iterator[Session]:
        with FencedTx(engine, tenant_id, app_id, claim).begin() as session:
            yield session

    return opener


# ---------------------------------------------------------------------------- sinks


class LeasedInvocationSink:
    """``InvocationSink``: one ``tool_invocation`` row per fenced transaction."""

    def __init__(self, opener: TxOpener, tenant_id: UUID, app_id: str) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id

    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        with self._opener() as session:
            ToolInvocationRepository(session, self._tenant_id, self._app_id).insert(
                mission_id, agent_run_id, row
            )


class LeasedEventSink:
    """``ToolEventSink``: one ``mission_event`` row per fenced transaction (actor kind system).

    ``for_runtime`` returns the agent-runtime ``EventSink`` view, actor kind ``agent_runtime``."""

    def __init__(
        self,
        opener: TxOpener,
        tenant_id: UUID,
        app_id: str,
        *,
        actor_subject: str,
        redactor: Redactor,
    ) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._actor = ActorIdentity(SYSTEM_ISSUER, actor_subject)
        self._redactor = redactor

    def append(
        self,
        mission_id: UUID,
        event_type: str,
        correlation_id: str,
        payload: dict[str, object],
    ) -> None:
        self._write(mission_id, event_type, correlation_id, payload, "system")

    def for_runtime(self, mission_id: UUID, correlation_id: str) -> RuntimeEventSink:
        """The agent-runtime ``EventSink`` port bound to one mission (R29.6, R29.7)."""

        return RuntimeEventSink(self, mission_id, correlation_id)

    def _write(
        self,
        mission_id: UUID,
        event_type: str,
        correlation_id: str,
        payload: dict[str, object],
        actor_kind: str,
    ) -> None:
        with self._opener() as session:
            MissionEventStore(session, self._tenant_id, self._app_id).append(
                mission_id,
                event_type,
                payload,
                correlation_id,
                self._actor,
                actor_kind,
                self._redactor,
            )


class RuntimeEventSink:
    """``agent_runtime.ports.EventSink`` for one mission.

    Events come from the agent runtime, so they carry actor issuer ``zogo-system``, the worker id
    as subject and actor kind ``agent_runtime``. The requester never becomes the event actor.
    The write is a blocking fenced transaction, so it runs off the event loop; a lost lease raises
    ``StaleLeaseError`` to the caller.
    """

    def __init__(self, sink: LeasedEventSink, mission_id: UUID, correlation_id: str) -> None:
        self._sink = sink
        self._mission_id = mission_id
        self._correlation_id = correlation_id

    async def append(self, event_type: str, payload: dict[str, object]) -> None:
        await asyncio.to_thread(
            self._sink._write,  # noqa: SLF001 (same module, one writer)
            self._mission_id,
            event_type,
            self._correlation_id,
            payload,
            "agent_runtime",
        )


_MISSION_CORRELATION = text(
    "SELECT correlation_id FROM platform.mission "
    "WHERE mission_id = CAST(:mission_id AS uuid) "
    "AND tenant_id = CAST(:tenant_id AS uuid) AND app_id = :app_id"
)


class LeasedPolicy:
    """``PolicyDecider`` and ``PolicyEvaluating`` over ``PolicyService``.

    Each call opens one fenced transaction, loads the stored rules read-only, evaluates, and stores
    the ``policy_decision`` row in that same transaction before returning the decision.
    """

    def __init__(
        self,
        opener: TxOpener,
        tenant_id: UUID,
        app_id: str,
        *,
        registry: ToolRegistry,
        settings: MissionSettings,
        environ: Mapping[str, str] | None = None,
        quarantined_rules: frozenset[str] = frozenset(),
    ) -> None:
        self._opener = opener
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._registry = registry
        self._settings = settings
        self._environ = environ
        self._quarantined = quarantined_rules

    def _service(self, session: Session) -> PolicyService:
        return PolicyService(
            self._tenant_id,
            self._app_id,
            SqlPolicyRuleSource(session, self._tenant_id, self._app_id),
            SqlPolicyDecisionSink(session, self._tenant_id, self._app_id),
            self._settings,
            self._environ,
            self._quarantined,
        )

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        with self._opener() as session:
            return self._service(session).evaluate(
                context, tool, granted_permissions, correlation_id, task_id
            )

    def decide(
        self,
        context: ActionContext,
        sensitivity: Sensitivity,
        approval_mandatory: bool,
    ) -> PolicyDecision:
        """The invoker already checked ``registration.permissions <= granted`` before this call,
        so the registration's own permissions are passed as the granted set."""

        tool = self._registry.resolve(context.tool_name, context.tool_version)
        if tool is None:
            return PolicyDecision(
                decision="deny", reason_code="tool_not_permitted", policy_version=1
            )
        with self._opener() as session:
            correlation_id = self._correlation_id(session, context.mission_id)
            return self._service(session).evaluate(
                context, tool, tool.permissions, correlation_id, None
            )

    def _correlation_id(self, session: Session, mission_id: UUID) -> str:
        row: Any = session.execute(
            _MISSION_CORRELATION,
            {
                "mission_id": str(mission_id),
                "tenant_id": str(self._tenant_id),
                "app_id": self._app_id,
            },
        ).first()
        return "-" if row is None or row[0] is None else str(row[0])


# ---------------------------------------------------------------------------- assembly


def build_shared_services(
    settings: MissionSettings,
    *,
    owner: str,
    registry: ToolRegistry | None = None,
    mission_types: dict[str, MissionTypeConfig] | None = None,
    providers: ProviderMap | None = None,
    agent_runtime: AgentRuntime | None = None,
    quarantined_rules: frozenset[str] = frozenset(),
    environ: Mapping[str, str] | None = None,
    redactor: Redactor | None = None,
    verifiers: Mapping[str, Verifier] | None = None,
) -> SharedServices:
    """``SharedServices`` whose per-claim sinks, policy and executor are lease-fenced."""

    tools = registry if registry is not None else ToolRegistry()
    redact = redactor if redactor is not None else Redactor()
    runtime: AgentRuntime = agent_runtime if agent_runtime is not None else UnconfiguredRuntime()
    adapters: ProviderMap = providers if providers is not None else {}

    def opener_for(engine: Engine, claim: DispatchClaim) -> TxOpener:
        return leased_opener(engine, UUID(claim.tenant_id), claim.app_id, claim)

    def invocations_for(engine: Engine, claim: DispatchClaim) -> LeasedInvocationSink:
        return LeasedInvocationSink(opener_for(engine, claim), UUID(claim.tenant_id), claim.app_id)

    def events_for(engine: Engine, claim: DispatchClaim) -> LeasedEventSink:
        return LeasedEventSink(
            opener_for(engine, claim),
            UUID(claim.tenant_id),
            claim.app_id,
            actor_subject=owner,
            redactor=redact,
        )

    def policy_for(engine: Engine, claim: DispatchClaim) -> LeasedPolicy:
        return LeasedPolicy(
            opener_for(engine, claim),
            UUID(claim.tenant_id),
            claim.app_id,
            registry=tools,
            settings=settings,
            environ=environ if environ is not None else os.environ,
            quarantined_rules=quarantined_rules,
        )

    def executor_for(
        engine: Engine, claim: DispatchClaim, fenced: DispatchFencedTxProvider
    ) -> ActionExecutorPort:
        store = leased_action_store(
            engine, UUID(claim.tenant_id), claim.app_id, claim, redactor=redact, actor_subject=owner
        )
        return ActionExecutor(
            tools, adapters, policy_for(engine, claim), store, fenced, redactor=redact
        )

    def runtime_for(deps: ToolBrokerDeps) -> AgentRuntime:
        return runtime

    verifier_map: Mapping[str, Verifier] = verifiers if verifiers is not None else {}
    verifier_timeout = float(getattr(settings, "verifier_timeout_seconds", 30))

    def verifier_for(engine: Engine, claim: DispatchClaim) -> VerificationService:
        """Lease-fenced checks. A rule without a registered Verifier is recorded as skipped."""
        store = leased_verification_store(
            engine, UUID(claim.tenant_id), claim.app_id, claim, redactor=redact
        )
        return VerificationService(store, verifier_map, timeout_seconds=verifier_timeout)

    return SharedServices(
        registry=tools,
        mission_types=mission_types if mission_types is not None else {},
        runner_settings=RunnerSettings(),
        housekeeping_runtime=runtime,
        runtime_for=runtime_for,
        invocations_for=invocations_for,
        events_for=events_for,
        policy_for=policy_for,
        executor_for=executor_for,
        verifier_for=verifier_for,
        redactor=redact,
    )


def default_owner() -> str:
    """Lease owner and event actor subject of this process."""

    return f"mission-worker-{socket.gethostname()}-{os.getpid()}"


def default_assembler(
    engines: AppEngines,
    settings: MissionSettings,
    owner: str,
    *,
    quarantined_rules: frozenset[str] = frozenset(),
) -> RunnerAssembler:
    """The production ``SqlRunnerAssembler`` over the per-app engines."""

    services = build_shared_services(settings, owner=owner, quarantined_rules=quarantined_rules)
    return SqlRunnerAssembler(engines, services, owner)
