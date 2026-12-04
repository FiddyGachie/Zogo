"""The ``home`` Module_Allowlist and App_Definition (Requirement 8.10).

Also holds ``register_home`` (R1.7): the explicit, ordered registration hook the API and the
Worker call once ``load_apps`` has loaded this definition. It is reached only through the
App_Definition (every module object exposes it as ``register_app``), never through a
platform-side import of the Home domain.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platform_core.registry import AppDefinition, definition_from_package

from .registry import (
    HomeRegistries,
    home_agent_definitions,
    home_default_policy_rules,
    home_mission_type_specs,
    home_required_rules,
    home_tool_entries,
    home_verifiers,
)
from .repositories import create_home_store
from .routes import build_router

_logger = logging.getLogger("zogo_home.registration")

HOME_REGISTRATION_FAILED: Final = "home_registration_failed"


@dataclass(frozen=True)
class ModuleStub:
    """One Home module of the Module_Allowlist.

    ``register_app`` is the registration hook the platform startup calls; every module carries
    the same ``register_home`` function, and the startup deduplicates by identity and calls it
    once.
    """

    name: str
    create_store: object | None = None
    build_router: object | None = None
    register_app: object | None = None


def _register_tools(registries: HomeRegistries) -> None:
    for entry in home_tool_entries():
        registries.tools.register(entry.registration, entry.adapter)


def _register_agent_definitions(registries: HomeRegistries) -> None:
    for definition in home_agent_definitions():
        registries.agents.register(definition)


def _register_mission_types(registries: HomeRegistries) -> None:
    for spec in home_mission_type_specs():
        registries.mission_types.add(spec)
    for (app_id, mission_type), rules in home_required_rules().items():
        registries.mission_types.add_rules(app_id, mission_type, rules)


def _register_verifiers(registries: HomeRegistries) -> None:
    for name, verifier in home_verifiers().items():
        registries.verifiers.add(name, verifier)


def _register_policy_rules(registries: HomeRegistries) -> None:
    for rule in home_default_policy_rules():
        registries.policy_rules.add(rule)


def register_home(registries: HomeRegistries) -> None:
    """Register the Home components in the fixed order of the design, or exit non-zero.

    Order: Tools, AgentDefinition, Mission_Types and required rules, Verifiers, default policy
    rules. Any failure logs ``home_registration_failed`` with the stage and exits with status 1
    before a port is bound or a Dispatch_Record is claimed.
    """
    for registry_name in ("tools", "agents", "mission_types", "verifiers", "policy_rules"):
        if getattr(registries, registry_name, None) is None:
            _logger.error("%s:missing_registry=%s", HOME_REGISTRATION_FAILED, registry_name)
            sys.exit(1)
    stages: tuple[tuple[str, Callable[[HomeRegistries], None]], ...] = (
        ("tools", _register_tools),
        ("agents", _register_agent_definitions),
        ("mission_types", _register_mission_types),
        ("verifiers", _register_verifiers),
        ("policy_rules", _register_policy_rules),
    )
    for stage_name, stage in stages:
        try:
            stage(registries)
        except Exception as error:  # noqa: BLE001 - the error code, not the value, is logged
            _logger.error(
                "%s:stage=%s:error=%s",
                HOME_REGISTRATION_FAILED,
                stage_name,
                type(error).__name__,
            )
            sys.exit(1)


HOME_MODULES: Final[Mapping[str, object]] = {
    name: ModuleStub(
        name,
        create_store=create_home_store if name == "home_routes" else None,
        build_router=build_router if name == "home_routes" else None,
        register_app=register_home,
    )
    for name in (
        "home_routes",
        "home_tools",
        "home_mission_types",
        "home_agents",
        "home_verifiers",
        "home_policies",
        "home_simulator",
    )
}


def get_app_definition() -> AppDefinition:
    """Manifest, Module_Allowlist and env template of the home app."""
    return definition_from_package(Path(__file__).resolve().parent, HOME_MODULES)
