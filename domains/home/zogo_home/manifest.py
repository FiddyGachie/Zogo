"""The ``home`` Module_Allowlist and App_Definition (Requirement 8.10)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platform_core.registry import AppDefinition, definition_from_package

from .repositories import create_home_store
from .routes import build_router


@dataclass(frozen=True)
class ModuleStub:
    name: str
    create_store: object | None = None
    build_router: object | None = None


HOME_MODULES: Final[Mapping[str, object]] = {
    name: ModuleStub(
        name,
        create_store=create_home_store if name == "home_routes" else None,
        build_router=build_router if name == "home_routes" else None,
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


def register_home(registries: object) -> None:
    """Explicit, ordered Home registration hook; failures are reported by the caller."""
    try:
        tools = getattr(registries, "tools", None)
        agents = getattr(registries, "agents", None)
        missions = getattr(registries, "missions", None)
        verifiers = getattr(registries, "verifiers", None)
        policies = getattr(registries, "policies", None)
        if any(registry is None for registry in (tools, agents, missions, verifiers, policies)):
            raise ValueError("missing Home registry")
    except Exception as error:
        raise RuntimeError("home_registration_failed") from error
