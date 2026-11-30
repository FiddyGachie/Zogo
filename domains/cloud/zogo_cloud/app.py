"""Entry point target of the ``zogo.apps`` group (``cloud = "zogo_cloud.app:get_app"``)."""

from __future__ import annotations

from platform_core.registry import AppDefinition

from .manifest import get_app_definition
from .missions.hooks import register_cloud_terminal_hooks


def get_app() -> AppDefinition:
    register_cloud_terminal_hooks()
    return get_app_definition()
