"""Entry point target of the fixture (``reference_third = "zogo_reference_third.app:get_app"``)."""

from __future__ import annotations

from pathlib import Path

from platform_core.registry import AppDefinition, definition_from_package

MODULES: dict[str, object] = {"reference_third_routes": object()}


def get_app() -> AppDefinition:
    return definition_from_package(Path(__file__).resolve().parent, MODULES)
