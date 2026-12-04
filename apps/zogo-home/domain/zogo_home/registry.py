"""Typed Home registration contracts and ordered stage hooks (R1.7).

The five startup registries (Tools, AgentDefinition, Mission_Types and their required rules,
Verifiers, default policy rules) are supplied by the platform startup of the API and the Worker
through ``zogo_api.app_registration.AppRegistries``, which satisfies ``HomeRegistries``.

Only the agent definition exists today, so it is the only component registered. Each other stage
is a typed hook that returns nothing until its task lands, so no registration is faked:

* ``home_tool_entries``: tasks 12.3 (four read Tools), 13.4 (``home_containment_precheck``),
  14.3 (``home_readback_collect``) and 14.2 (``home_valve_close``).
* ``home_mission_type_specs`` / ``home_required_rules``: tasks 16.1 and 16.2.
* ``home_verifiers``: task 15.2.
* ``home_default_policy_rules``: task 14.1 (the default ``home`` rule with
  ``approval_ttl_seconds`` 300 for ``home_valve_close``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from agent_runtime.schemas.definition import AgentDefinition
from agent_runtime.tools.invoker_ports import ToolAdapter
from mission_core.domain.models import ToolRegistration
from mission_core.services.mission_catalog import MissionTypeSpec
from mission_core.services.verification_engine import RuleSpec, Verifier
from policy.evaluator import PolicyRule

from .agent import get_agent_definition


class ToolRegistrySink(Protocol):
    """The mission-core ``ToolRegistry`` register API (explicit, in-code, adapter-bound)."""

    def register(self, registration: ToolRegistration, adapter: ToolAdapter) -> None: ...


class AgentRegistrySink(Protocol):
    """The agent-runtime ``AgentRegistry`` register API."""

    def register(self, definition: AgentDefinition) -> None: ...


class MissionTypeSink(Protocol):
    """Startup sink for Mission_Types and their required Verification_Rules."""

    def add(self, spec: MissionTypeSpec) -> None: ...

    def add_rules(self, app_id: str, mission_type: str, rules: Iterable[RuleSpec]) -> None: ...


class VerifierSink(Protocol):
    """Startup sink for Verifiers by Verification_Rule verifier name."""

    def add(self, name: str, verifier: Verifier) -> None: ...


class PolicyRuleSink(Protocol):
    """Startup sink for default policy rules."""

    def add(self, rule: PolicyRule) -> None: ...


class HomeRegistries(Protocol):
    """The five startup registries, built by the platform startup and passed to the Home hook."""

    tools: ToolRegistrySink
    agents: AgentRegistrySink
    mission_types: MissionTypeSink
    verifiers: VerifierSink
    policy_rules: PolicyRuleSink


@dataclass(frozen=True)
class HomeToolEntry:
    """One Tool registration with its adapter: the only unit the Tool_Registry accepts."""

    registration: ToolRegistration
    adapter: ToolAdapter


def home_tool_entries() -> tuple[HomeToolEntry, ...]:
    """Home Tools with adapters. Empty until tasks 12.3, 13.4, 14.2 and 14.3 land.

    No Tool is registered today, so the registry starts empty and deny-by-default holds: no
    write-capable and no read Tool is enabled, because an adapter, not a declaration, is what
    enables a Tool.
    """
    return ()


def home_agent_definitions() -> tuple[AgentDefinition, ...]:
    """The ``home_hazard_investigator`` definition (task 12.2 keeps its contents current)."""
    return (get_agent_definition(),)


def home_mission_type_specs() -> tuple[MissionTypeSpec, ...]:
    """Mission_Type specs. Empty until tasks 16.1 (investigation) and 16.2 (containment) land."""
    return ()


def home_required_rules() -> Mapping[tuple[str, str], tuple[RuleSpec, ...]]:
    """Required Verification_Rules per (app_id, mission_type). Empty until tasks 16.1 and 16.2."""
    return {}


def home_verifiers() -> Mapping[str, Verifier]:
    """Verifiers by name. Empty until task 15.2 lands."""
    return {}


def home_default_policy_rules() -> tuple[PolicyRule, ...]:
    """Default policy rules. Empty until task 14.1 seeds the ``home`` rule (TTL 300)."""
    return ()
