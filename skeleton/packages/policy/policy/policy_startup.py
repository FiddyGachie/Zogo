"""Policy startup self-checks (R25, R11.12 to R11.15).

``policy_startup_checks`` runs in the API and in the Worker before the first claim. It
returns a frozen ``StartupCheckReport`` that implements the ``DisabledTools`` protocol of
``ToolInvoker`` and answers ``is_mission_type_available`` for the route layer.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4

from mission_core.domain.models import (
    ActionContext,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.settings import MissionSettings, effective_approval_ttl

from policy.evaluator import APPROVAL_REQUIRED_CLASS, PolicyRule, evaluate

_LOG = logging.getLogger(__name__)

SELFCHECK_APP_ID = "startup-selfcheck"
SELFCHECK_ROLE = "member"

ToolKey = tuple[str, str]

Evaluator = Callable[..., PolicyDecision]


class StartupRuleSource(Protocol):
    """Read-only access to every stored rule, across apps, for the startup comparison."""

    def load_all_rules(self) -> Sequence[PolicyRule]: ...


@dataclass(frozen=True)
class NoStartupRules:
    """Rule source for processes that have no stored rules to compare yet."""

    def load_all_rules(self) -> Sequence[PolicyRule]:
        return ()


@dataclass(frozen=True)
class StartupCheckReport:
    disabled_tools: frozenset[ToolKey] = frozenset()
    quarantined_rules: frozenset[str] = frozenset()
    mission_type_allowlists: Mapping[str, frozenset[ToolKey]] = field(default_factory=dict)

    def is_disabled(self, name: str, version: str) -> bool:
        """``DisabledTools`` protocol of ``ToolInvoker``."""
        return (name, version) in self.disabled_tools

    def is_quarantined(self, rule_id: str) -> bool:
        return rule_id in self.quarantined_rules

    def is_mission_type_available(self, mission_type: str) -> bool:
        """False when the Mission_Type allowlist holds a disabled Tool (route maps to 503)."""
        allowlist = self.mission_type_allowlists.get(mission_type, frozenset())
        return not (allowlist & self.disabled_tools)


def _tool_needs_ttl_check(registration: ToolRegistration) -> bool:
    return registration.approval_mandatory or registration.sensitivity in APPROVAL_REQUIRED_CLASS


def _approval_self_check(
    registration: ToolRegistration,
    settings: MissionSettings,
    evaluator: Evaluator,
    environ: Mapping[str, str] | None,
) -> bool:
    """True when the evaluator returns ``require_approval`` for a permissive matching rule."""
    effective = effective_approval_ttl(SELFCHECK_APP_ID, settings, environ)
    context = ActionContext(
        tenant_id=uuid4(),
        app_id=SELFCHECK_APP_ID,
        actor_issuer="startup-selfcheck",
        actor_subject="startup-selfcheck",
        actor_role=SELFCHECK_ROLE,
        mission_id=uuid4(),
        tool_name=registration.name,
        tool_version=registration.version,
        resource="startup-selfcheck",
        operation="startup-selfcheck",
    )
    synthetic = PolicyRule(
        rule_id="startup-synthetic",
        app_id=SELFCHECK_APP_ID,
        tool_name=registration.name,
        allow_self_approval=True,
        approval_ttl_seconds=effective,
    )
    decision = evaluator(
        context,
        registration.sensitivity,
        (synthetic,),
        effective,
        approval_mandatory=True,
        granted_permissions=registration.permissions,
        required_permissions=registration.permissions,
    )
    return bool(decision.decision == "require_approval")


def policy_startup_checks(
    registry: ToolRegistry,
    rule_source: StartupRuleSource,
    settings: MissionSettings,
    *,
    mission_type_allowlists: Mapping[str, frozenset[ToolKey]] | None = None,
    evaluator: Evaluator = evaluate,
    environ: Mapping[str, str] | None = None,
) -> StartupCheckReport:
    """Run the approval self-check and the approval TTL ceiling comparison.

    Failures are logged at ERROR with names, app and TTL values only, never payloads.
    """
    allowlists = {key: frozenset(value) for key, value in (mission_type_allowlists or {}).items()}
    registrations = registry.registrations()

    disabled: set[ToolKey] = set()
    for registration in registrations:
        if not registration.approval_mandatory:
            continue
        if _approval_self_check(registration, settings, evaluator, environ):
            continue
        key = (registration.name, registration.version)
        disabled.add(key)
        dependents = sorted(name for name, tools in allowlists.items() if key in tools)
        _LOG.error(
            "approval self-check failed, tool disabled: tool=%s version=%s mission_types=%s",
            registration.name,
            registration.version,
            ",".join(dependents),
        )

    quarantined: set[str] = set()
    for rule in rule_source.load_all_rules():
        applies = rule.approval_mandatory or any(
            _tool_needs_ttl_check(registration)
            for registration in registrations
            if rule.tool_name in {"*", registration.name}
        )
        if not applies:
            continue
        effective = effective_approval_ttl(rule.app_id, settings, environ)
        if rule.approval_ttl_seconds > effective:
            quarantined.add(rule.rule_id)
            _LOG.error(
                "policy rule quarantined: rule=%s app=%s stored_ttl=%s effective_ttl=%s",
                rule.rule_id,
                rule.app_id,
                rule.approval_ttl_seconds,
                effective,
            )

    return StartupCheckReport(
        disabled_tools=frozenset(disabled),
        quarantined_rules=frozenset(quarantined),
        mission_type_allowlists=allowlists,
    )


def disabled_mandatory_tools(
    mandatory_tools: Iterable[tuple[str, Sensitivity]],
    context_for_tool: Callable[[str], ActionContext],
    rules: tuple[PolicyRule, ...],
    effective_ttl_seconds: int,
) -> frozenset[str]:
    disabled: set[str] = set()
    for tool_name, sensitivity in mandatory_tools:
        context = context_for_tool(tool_name)
        synthetic = PolicyRule(
            rule_id="startup-synthetic",
            app_id=context.app_id,
            tool_name=tool_name,
            allow_self_approval=True,
            approval_ttl_seconds=max(60, min(effective_ttl_seconds, 86400)),
        )
        decision = evaluate(
            context,
            sensitivity,
            (*rules, synthetic),
            effective_ttl_seconds,
            approval_mandatory=True,
        )
        if decision.decision != "require_approval":
            disabled.add(tool_name)
    return frozenset(disabled)
