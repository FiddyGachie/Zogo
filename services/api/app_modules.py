"""Composition_Root: transitional App_Definition source for apps not yet migrated (R8.20).

Apps declare a ``zogo.apps`` entry point in their own ``domains/<app>/pyproject.toml`` and are
discovered by ``platform_core.registry.load_apps``. This file exists only as a mechanism for an
app that has no entry point yet. Every app in the reference set (``cloud``, ``home``) is migrated,
so it supplies none. It must not import ``domains`` or any app package.
"""

from __future__ import annotations

from platform_core.registry import AppDefinition


def composition_root_definitions() -> list[AppDefinition]:
    """App_Definitions of unmigrated apps. Empty in the reference set."""
    return []
