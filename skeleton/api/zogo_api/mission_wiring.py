"""Per-app adapters for the mission routes (create, read, cancel, reconcile).

``SqlMissionCanceller``, ``SqlMissionReconciler``, ``SqlMissionReader`` and the create opener each
bind one engine. The API holds one engine
per app (the role of that app, so RLS and grants apply), so these adapters pick the engine of the
request's app, which ``require_app`` has already validated, and delegate per call. Nothing is
cached and no tenant or app value comes from the client.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from mission_core.repositories.approval_tx import SqlApprovalDecider
from mission_core.repositories.create_tx import create_tx_opener
from mission_core.repositories.mission_read import SqlMissionReader
from mission_core.repositories.reconcile_tx import SqlMissionCanceller, SqlMissionReconciler
from mission_core.services.approval_ports import ApprovalDecisionOutcome
from mission_core.services.approval_service import ApprovalActor
from mission_core.services.cancel_ports import CancelActor, CancelCommand, CancelResult
from mission_core.services.create_ports import CreateActor, CreateCommand, CreateResult
from mission_core.services.mission_catalog import MissionCatalog, StaticMissionCatalog
from mission_core.services.mission_read_ports import EventView, EvidenceView, MissionDetail
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileResult,
)
from mission_core.services.required_rules import MissionTypeRuleRegistry, RuleRegistry
from platform_core.db import AppEngines
from zogo_observability import Redactor


class PerAppMissionCanceller:
    def __init__(
        self, engines: AppEngines, service: MissionService, *, redactor: Redactor | None = None
    ) -> None:
        self._engines = engines
        self._service = service
        self._redactor = redactor

    def cancel(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult:
        inner = SqlMissionCanceller(
            self._engines.for_app(app_id), self._service, redactor=self._redactor
        )
        return inner.cancel(tenant_id, app_id, actor, mission_id, cmd)


class PerAppMissionReconciler:
    def __init__(
        self, engines: AppEngines, service: MissionService, *, redactor: Redactor | None = None
    ) -> None:
        self._engines = engines
        self._service = service
        self._redactor = redactor

    def reconcile(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult:
        inner = SqlMissionReconciler(
            self._engines.for_app(app_id), self._service, redactor=self._redactor
        )
        return inner.reconcile(tenant_id, app_id, actor, mission_id, cmd)


class PerAppApprovalDecider:
    """``SqlApprovalDecider`` over the engine of the request's app."""

    def __init__(self, engines: AppEngines, *, redactor: Redactor | None = None) -> None:
        self._engines = engines
        self._redactor = redactor

    def decide(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ApprovalActor,
        approval_id: UUID,
        decision: Literal["approve", "deny"],
        rationale: str,
    ) -> ApprovalDecisionOutcome:
        inner = SqlApprovalDecider(self._engines.for_app(app_id), redactor=self._redactor)
        return inner.decide(tenant_id, app_id, actor, approval_id, decision, rationale)


class PerAppMissionCreator:
    """``MissionService.create`` over the engine of the request's app, one transaction per call."""

    def __init__(
        self,
        engines: AppEngines,
        service: MissionService,
        rule_registry: RuleRegistry,
        *,
        redactor: Redactor | None = None,
    ) -> None:
        self._engines = engines
        self._service = service
        self._rule_registry = rule_registry
        self._redactor = redactor

    def create(
        self, tenant_id: UUID, app_id: str, actor: CreateActor, cmd: CreateCommand
    ) -> CreateResult:
        opener = create_tx_opener(
            self._engines.for_app(app_id), tenant_id, app_id, redactor=self._redactor
        )
        return self._service.create(opener, actor, cmd, rule_registry=self._rule_registry)


class PerAppMissionReader:
    """``SqlMissionReader`` over the engine of the request's app."""

    def __init__(self, engines: AppEngines) -> None:
        self._engines = engines

    def _reader(self, app_id: str) -> SqlMissionReader:
        return SqlMissionReader(self._engines.for_app(app_id))

    def get_mission(self, tenant_id: UUID, app_id: str, mission_id: UUID) -> MissionDetail | None:
        return self._reader(app_id).get_mission(tenant_id, app_id, mission_id)

    def list_events(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, after_sequence: int, limit: int
    ) -> list[EventView] | None:
        return self._reader(app_id).list_events(
            tenant_id, app_id, mission_id, after_sequence, limit
        )

    def list_evidence(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, label: str | None, limit: int
    ) -> list[EvidenceView] | None:
        return self._reader(app_id).list_evidence(tenant_id, app_id, mission_id, label, limit)


def wire_mission_services(
    app: object,
    engines: AppEngines | None,
    *,
    catalog: MissionCatalog | None = None,
    rule_registry: RuleRegistry | None = None,
    terminal_hook_max_attempts: int = 3,
) -> None:
    """Set the mission ports on ``app.state``.

    ``mission_canceller``, ``mission_reconciler``, ``mission_reader``, ``mission_creator`` and
    ``mission_catalog``. Without an engine nothing is set, so the routes keep answering 503
    ``feature_disabled``. The default catalog and rule registry are empty: no Mission_Type is
    registered until a domain supplies one, so every creation answers ``unknown_mission_type``.
    """

    if engines is None:
        return
    state = app.state  # type: ignore[attr-defined]
    service = MissionService(terminal_hook_max_attempts)
    redactor = Redactor()
    state.mission_canceller = PerAppMissionCanceller(engines, service, redactor=redactor)
    state.mission_reconciler = PerAppMissionReconciler(engines, service, redactor=redactor)
    state.mission_reader = PerAppMissionReader(engines)
    state.approval_decider = PerAppApprovalDecider(engines, redactor=redactor)
    state.mission_catalog = catalog if catalog is not None else StaticMissionCatalog()
    state.mission_creator = PerAppMissionCreator(
        engines,
        service,
        rule_registry if rule_registry is not None else MissionTypeRuleRegistry({}),
        redactor=redactor,
    )
