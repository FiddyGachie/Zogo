from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter
from platform_core.registry import AppDefinition, definition_from_package

from .policies import status_desk_policy_rules
from .routes import build_router, create_store
from .tools.components_list import status_desk_components_list_registration
from .tools.notice_publish import status_desk_notice_publish_registration
from .tools.notice_read_back import status_desk_notice_read_back_registration


@dataclass(frozen=True)
class RoutesModule:
    """The API reads ``create_store`` and ``build_router`` from a module by name."""

    name: str
    create_store: Callable[[], object]
    build_router: Callable[[], APIRouter]


STATUS_DESK_MODULES = {
    "status_desk_routes": RoutesModule("status_desk_routes", create_store, build_router),
    "status_desk_tools": (
        status_desk_components_list_registration(),
        status_desk_notice_publish_registration(),
        status_desk_notice_read_back_registration(),
    ),
    "status_desk_mission_types": object(),
    "status_desk_agents": object(),
    "status_desk_verifiers": object(),
    "status_desk_policies": status_desk_policy_rules(),
}


def get_app() -> AppDefinition:
    return definition_from_package(Path(__file__).resolve().parent, STATUS_DESK_MODULES)
