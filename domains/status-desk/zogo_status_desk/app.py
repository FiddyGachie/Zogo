from __future__ import annotations

from pathlib import Path

from platform_core.registry import AppDefinition, definition_from_package

from .policies import status_desk_policy_rules
from .routes import router
from .tools.components_list import status_desk_components_list_registration
from .tools.notice_publish import status_desk_notice_publish_registration
from .tools.notice_read_back import status_desk_notice_read_back_registration


STATUS_DESK_MODULES = {
    "status_desk_routes": router,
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
