"""PolicyService: loads rules read-only and persists every decision before use."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Protocol
from uuid import UUID

from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    ScopeViolationError,
    ToolRegistration,
)
from mission_core.settings import MissionSettings, effective_approval_ttl

from policy.evaluator import PolicyRule, evaluate

_LOG = logging.getLogger(__name__)
POLICY_VERSION = 1


class PolicyRuleSource(Protocol):
    """Read-only rule access. No mutation method exists."""

    def load_rules(self) -> Sequence[PolicyRule]: ...


class PolicyDecisionSink(Protocol):
    def insert_decision(
        self,
        mission_id: UUID,
        task_id: UUID | None,
        action_context: dict[str, object],
        decision: str,
        reason_code: str,
        policy_version: str,
        correlation_id: str,
    ) -> None: ...


class PolicyService:
    def __init__(
        self,
        tenant_id: UUID,
        app_id: str,
        rules: PolicyRuleSource,
        decisions: PolicyDecisionSink,
        settings: MissionSettings,
        environ: Mapping[str, str] | None = None,
        quarantined_rules: frozenset[str] = frozenset(),
    ) -> None:
        self._quarantined = quarantined_rules
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._rules = rules
        self._decisions = decisions
        self._settings = settings
        self._environ = environ

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        """Evaluate, persist the decision, then return it.

        Tenant and app come only from the service scope. A context for another
        scope is refused. Any load or persistence failure raises, so no
        decision is ever acted on without a stored record.
        """
        if context.tenant_id != self._tenant_id or context.app_id != self._app_id:
            raise ScopeViolationError("action context outside the policy scope")
        if context.tool_name != tool.name or context.tool_version != tool.version:
            raise ScopeViolationError("action context does not match the tool")
        effective = effective_approval_ttl(context.app_id, self._settings, self._environ)
        loaded = tuple(self._rules.load_rules())
        rules = tuple(rule for rule in loaded if rule.rule_id not in self._quarantined)
        decision = evaluate(
            context,
            tool.sensitivity,
            rules,
            effective,
            approval_mandatory=tool.approval_mandatory,
            granted_permissions=granted_permissions,
            required_permissions=tool.permissions,
            policy_version=POLICY_VERSION,
        )
        if decision.reason_code == "no_matching_rule" and any(
            rule.rule_id in self._quarantined and rule.matches(context) for rule in loaded
        ):
            # The only match was quarantined at startup: report the real cause.
            decision = PolicyDecision(
                decision="deny",
                reason_code="approval_ttl_mismatch",
                policy_version=POLICY_VERSION,
            )
        if decision.reason_code == "approval_ttl_mismatch":
            for rule in loaded:
                if rule.matches(context) and rule.approval_ttl_seconds > effective:
                    _LOG.error(
                        "policy rule quarantined: rule=%s app=%s stored_ttl=%s effective_ttl=%s",
                        rule.rule_id,
                        rule.app_id,
                        rule.approval_ttl_seconds,
                        effective,
                    )
        self._decisions.insert_decision(
            context.mission_id,
            task_id,
            context.model_dump(mode="json"),
            decision.decision,
            decision.reason_code,
            str(decision.policy_version),
            correlation_id,
        )
        return decision
