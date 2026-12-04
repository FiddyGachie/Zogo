"""Deterministic mission policy evaluator (pure, default deny, no model input)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Literal

from mission_core.domain.models import ActionContext, PolicyDecision, Sensitivity

WRITE_ROLES = frozenset({"member", "admin", "owner"})
APPROVAL_REQUIRED_CLASS = frozenset(
    {
        Sensitivity.DESTRUCTIVE,
        Sensitivity.SECURITY_CONTROL,
        Sensitivity.PRODUCTION_CHANGE,
        Sensitivity.DEVICE_ACTUATION,
    }
)
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 86400


@dataclass(frozen=True)
class PolicyRule:
    rule_id: str
    app_id: str
    effect: Literal["allow"] = "allow"
    tool_name: str = "*"
    resource_pattern: str = "*"
    operation: str = "*"
    approval_mandatory: bool = False
    allow_self_approval: bool = False
    approval_ttl_seconds: int = 900

    def __post_init__(self) -> None:
        if self.effect != "allow":
            raise ValueError("only allow rules exist")
        if not MIN_TTL_SECONDS <= self.approval_ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError("approval_ttl_seconds must be between 60 and 86400")

    def matches(self, context: ActionContext) -> bool:
        return (
            self.app_id == context.app_id
            and self.tool_name in {"*", context.tool_name}
            and self.operation in {"*", context.operation}
            and fnmatchcase(context.resource, self.resource_pattern)
        )


def _deny(reason: str, policy_version: int) -> PolicyDecision:
    return PolicyDecision(decision="deny", reason_code=reason, policy_version=policy_version)


def evaluate(
    context: ActionContext,
    sensitivity: Sensitivity,
    rules: Iterable[PolicyRule],
    effective_ttl_seconds: int,
    approval_mandatory: bool = False,
    *,
    granted_permissions: frozenset[str] = frozenset(),
    required_permissions: frozenset[str] = frozenset(),
    policy_version: int = 1,
) -> PolicyDecision:
    """Return the decision for ``context``.

    Order: read permission check or write role check, rule match (write only),
    TTL ceiling quarantine, approval requirement. No rule field lowers a
    ``require_approval`` result, and a ``deny`` is never changed.
    """
    write_capable = sensitivity != Sensitivity.READ
    if write_capable:
        if context.actor_role not in WRITE_ROLES:
            return _deny("role_insufficient", policy_version)
    elif not required_permissions <= granted_permissions:
        return _deny("permission_missing", policy_version)

    matching = sorted(
        (rule for rule in rules if rule.matches(context)), key=lambda rule: rule.rule_id
    )
    if write_capable and not matching:
        return _deny("no_matching_rule", policy_version)

    in_class = sensitivity in APPROVAL_REQUIRED_CLASS
    usable = [
        rule
        for rule in matching
        if not (
            (in_class or approval_mandatory or rule.approval_mandatory)
            and rule.approval_ttl_seconds > effective_ttl_seconds
        )
    ]
    if matching and not usable:
        return _deny("approval_ttl_mismatch", policy_version)

    chosen = usable[0] if usable else None
    ttl = (
        min(chosen.approval_ttl_seconds, effective_ttl_seconds)
        if chosen is not None
        else effective_ttl_seconds
    )
    rule_id = chosen.rule_id if chosen is not None else None
    self_approval = chosen.allow_self_approval if chosen is not None else False

    if in_class or approval_mandatory or (chosen is not None and chosen.approval_mandatory):
        if in_class:
            reason = "approval_required"
        elif approval_mandatory:
            reason = "approval_mandatory"
        else:
            reason = "rule_requires_approval"
        return PolicyDecision(
            decision="require_approval",
            reason_code=reason,
            policy_version=policy_version,
            approval_ttl_seconds=ttl,
            rule_id=rule_id,
            allow_self_approval=self_approval,
        )
    return PolicyDecision(
        decision="allow",
        reason_code="rule_allowed" if write_capable else "read_allowed",
        policy_version=policy_version,
        approval_ttl_seconds=ttl if chosen is not None else None,
        rule_id=rule_id,
        allow_self_approval=self_approval,
    )
