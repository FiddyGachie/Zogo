"""Mission_Type verification rules and the creation-time snapshot ports (R18.13).

``MissionTypeRuleRegistry`` is the only server-side source of the rules a Mission_Type requires.
``RequiredRuleWriter`` copies them into ``mission_required_rule`` and is implemented over the
creation transaction, so the snapshot commits or rolls back with the mission insert.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Protocol
from uuid import UUID

from mission_core.services.verification_engine import RuleSpec


class RuleRegistry(Protocol):
    def rules_for(self, app_id: str, mission_type: str) -> tuple[RuleSpec, ...]: ...


class RequiredRuleWriter(Protocol):
    def snapshot(self, mission_id: UUID, rules: tuple[RuleSpec, ...]) -> None:
        """Insert the rules for the mission, ignoring rows that already exist."""


class MissionTypeRuleRegistry:
    """Immutable ``(app_id, mission_type) -> rules`` map filled at startup."""

    def __init__(self, rules: Mapping[tuple[str, str], Iterable[RuleSpec]]) -> None:
        self._rules = {key: tuple(value) for key, value in rules.items()}

    def rules_for(self, app_id: str, mission_type: str) -> tuple[RuleSpec, ...]:
        return self._rules.get((app_id, mission_type), ())
