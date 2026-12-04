"""SQL access for policy data. Rules are SELECT only; decisions are INSERT only."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from policy.evaluator import PolicyRule

_LOG = logging.getLogger(__name__)


def parse_rule(
    rule_id: object,
    app_id: str,
    approval_ttl_seconds: int,
    definition: object,
) -> PolicyRule | None:
    """Build a rule from a stored row, or None when malformed (fail closed)."""
    if not isinstance(definition, Mapping) or definition.get("effect") != "allow":
        return None
    tool_name = definition.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name:
        return None
    resource = definition.get("resource_pattern", "*")
    operation = definition.get("operation", "*")
    flags = (
        definition.get("allow_self_approval", False),
        definition.get("approval_mandatory", False),
    )
    if not isinstance(resource, str) or not isinstance(operation, str):
        return None
    if not all(isinstance(flag, bool) for flag in flags):
        return None
    try:
        return PolicyRule(
            rule_id=str(rule_id),
            app_id=app_id,
            tool_name=tool_name,
            resource_pattern=resource,
            operation=operation,
            allow_self_approval=flags[0],
            approval_mandatory=flags[1],
            approval_ttl_seconds=approval_ttl_seconds,
        )
    except ValueError:
        return None


class SqlPolicyRuleSource:
    def __init__(self, session: Session, tenant_id: UUID, app_id: str) -> None:
        self._session = session
        self._tenant_id = tenant_id
        self._app_id = app_id

    def load_rules(self) -> tuple[PolicyRule, ...]:
        rows = self._session.execute(
            text(
                "SELECT rule_id, approval_ttl_seconds, definition FROM platform.policy_rule "
                "WHERE tenant_id = :tenant_id AND app_id = :app_id ORDER BY rule_id"
            ),
            {"tenant_id": self._tenant_id, "app_id": self._app_id},
        ).all()
        rules: list[PolicyRule] = []
        for rule_id, ttl, definition in rows:
            raw = json.loads(definition) if isinstance(definition, str) else definition
            rule = parse_rule(rule_id, self._app_id, int(ttl), raw)
            if rule is None:
                _LOG.error("malformed policy rule ignored: rule=%s app=%s", rule_id, self._app_id)
                continue
            rules.append(rule)
        return tuple(rules)


class SqlPolicyDecisionSink:
    def __init__(self, session: Session, tenant_id: UUID, app_id: str) -> None:
        self._session = session
        self._tenant_id = tenant_id
        self._app_id = app_id

    def insert_decision(
        self,
        mission_id: UUID,
        task_id: UUID | None,
        action_context: dict[str, object],
        decision: str,
        reason_code: str,
        policy_version: str,
        correlation_id: str,
    ) -> None:
        self._session.execute(
            text(
                "INSERT INTO platform.policy_decision "
                "(decision_id, tenant_id, app_id, mission_id, task_id, action_context, "
                "decision, reason_code, policy_version, correlation_id) "
                "VALUES (:decision_id, :tenant_id, :app_id, :mission_id, :task_id, "
                "CAST(:action_context AS json), :decision, :reason_code, :policy_version, "
                ":correlation_id)"
            ),
            {
                "decision_id": uuid4(),
                "tenant_id": self._tenant_id,
                "app_id": self._app_id,
                "mission_id": mission_id,
                "task_id": task_id,
                "action_context": json.dumps(action_context, sort_keys=True),
                "decision": decision,
                "reason_code": reason_code,
                "policy_version": policy_version,
                "correlation_id": correlation_id,
            },
        )
