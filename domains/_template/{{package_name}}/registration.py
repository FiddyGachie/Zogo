"""The ``register_{{app_id}}`` hook the API and the worker call at startup.

The platform finds it through the App_Definition: every module object in ``app.MODULES`` exposes
it as ``register_app``, the startup de-duplicates by identity and calls it once.

Stages run in a fixed order. A failure logs ``{{app_id}}_registration_failed`` with the stage
name and exits with status 1, before a port is bound or a mission is claimed:

1. Tools (registration + adapter)
2. AgentDefinitions
3. MissionTypes and their required rules
4. Verifiers
5. PolicyRules
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from agent_runtime.schemas.definition import AgentDefinition
from zogo_api.app_registration import AppRegistries

from .mission_types import build_mission_type_specs, build_required_rules
from .policies import build_policy_rules
from .tools import build_tool_entries
from .verifiers import build_verifiers

_logger = logging.getLogger("{{package_name}}.registration")

REGISTRATION_FAILED = "{{app_id}}_registration_failed"


def build_agent_definitions() -> tuple[AgentDefinition, ...]:
    """Agents are optional. Prefer deterministic tasks; add an agent only where interpretation
    is genuinely needed, with a tool allowlist, timeout and budgets (see
    ``apps/zogo-home/domain/zogo_home/agent.py``). Empty means no agent is registered.
    """
    return ()


def _register_tools(registries: AppRegistries) -> None:
    for entry in build_tool_entries():
        registries.tools.register(entry.registration, entry.adapter)


def _register_agents(registries: AppRegistries) -> None:
    for definition in build_agent_definitions():
        registries.agents.register(definition)


def _register_mission_types(registries: AppRegistries) -> None:
    for spec in build_mission_type_specs():
        registries.mission_types.add(spec)
    for (app_id, mission_type), rules in build_required_rules().items():
        registries.mission_types.add_rules(app_id, mission_type, rules)


def _register_verifiers(registries: AppRegistries) -> None:
    for name, verifier in build_verifiers().items():
        registries.verifiers.add(name, verifier)


def _register_policy_rules(registries: AppRegistries) -> None:
    for rule in build_policy_rules():
        registries.policy_rules.add(rule)


_STAGES: tuple[tuple[str, Callable[[AppRegistries], None]], ...] = (
    ("tools", _register_tools),
    ("agents", _register_agents),
    ("mission_types", _register_mission_types),
    ("verifiers", _register_verifiers),
    ("policy_rules", _register_policy_rules),
)


def register_{{app_id}}(registries: AppRegistries) -> None:
    for stage_name, stage in _STAGES:
        try:
            stage(registries)
        except Exception as error:  # noqa: BLE001 - log the error type, never the value
            _logger.error(
                "%s:stage=%s:error=%s", REGISTRATION_FAILED, stage_name, type(error).__name__
            )
            sys.exit(1)
