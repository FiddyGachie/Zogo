from pathlib import Path

from platform_core.registry import AppDefinition, definition_from_package

MODULES = {
    "{{app_id}}_routes": object(),
    "{{app_id}}_tools": object(),
    "{{app_id}}_mission_types": object(),
    "{{app_id}}_agents": object(),
    "{{app_id}}_verifiers": object(),
    "{{app_id}}_policies": object(),
}


def get_app() -> AppDefinition:
    return definition_from_package(Path(__file__).resolve().parent, MODULES)
