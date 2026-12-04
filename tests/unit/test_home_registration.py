"""Task 1.3: the ``home`` App_Manifest, ``register_home`` and the generic startup wiring.

Covers the manifest content (seven modules, ``storage_prefix`` ``home/``, exactly the six
``required_permissions``), ``register_home`` (ordered stages, one real AgentDefinition today,
deny-by-default Tools, non-zero exit on failure) and the generic loader/startup path (``home``
is discovered through its entry point with no core file importing the Home domain).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from mission_core.registry.tools import ToolRegistry
from platform_core.registry import AppRegistry, load_apps
from platform_core.registry.registry import AppDefinition
from zogo_api.app_registration import build_app_registries, register_loaded_apps
from zogo_home.manifest import HOME_MODULES, get_app_definition, register_home
from zogo_home.registry import HomeRegistries

ROOT = Path(__file__).resolve().parents[2]

REQUIRED_PERMISSIONS = {
    "home.readings.read",
    "home.readback.read",
    "home.sensors.read",
    "home.incidents.read",
    "home.devices.read",
    "home.valve.actuate",
}
HOME_MODULE_NAMES = {
    "home_routes",
    "home_tools",
    "home_mission_types",
    "home_agents",
    "home_verifiers",
    "home_policies",
    "home_simulator",
}


def test_home_manifest_content_matches_the_specification() -> None:
    definition = get_app_definition()
    manifest = definition.manifest
    assert manifest["app_id"] == "home"
    assert manifest["storage_prefix"] == "home/"
    modules = cast("Iterable[str]", manifest["modules"])
    permissions = cast("Iterable[str]", manifest["required_permissions"])
    assert set(modules) == HOME_MODULE_NAMES
    assert set(permissions) == REQUIRED_PERMISSIONS
    assert set(definition.modules) == HOME_MODULE_NAMES
    assert set(HOME_MODULES) == HOME_MODULE_NAMES


def test_every_home_module_reaches_the_same_registration_hook() -> None:
    definition = get_app_definition()
    hooks = {
        id(hook)
        for hook in (getattr(m, "register_app", None) for m in definition.modules.values())
        if callable(hook)
    }
    # One hook identity across all seven modules: the startup calls it once.
    assert hooks == {id(register_home)}


def test_register_home_registers_only_what_exists_today() -> None:
    registries = build_app_registries()
    register_home(cast(HomeRegistries, registries))

    # The one component that exists: the read-only investigation agent.
    assert registries.agents.get("home_hazard_investigator", "1.0.0") is not None

    # Deny-by-default: no Tool is enabled at all, so no write-capable Tool either. The
    # Tools arrive with tasks 12.3, 13.4, 14.2 and 14.3, each bound to an adapter.
    assert registries.tools.registrations() == ()
    assert not any(
        ToolRegistry.is_write_capable(registration)
        for registration in registries.tools.registrations()
    )
    for name in ("home_valve_close", "home_readback_collect"):
        assert not registries.tools.is_registered(name, "1.0.0")

    # The other stages are typed extension points, empty until their tasks land.
    assert registries.mission_types.catalog().get("home", "home_hazard_investigation") is None
    assert registries.mission_types.rule_registry().rules_for("home", "home_containment") == ()
    assert registries.verifiers.to_mapping() == {}
    assert registries.policy_rules.rules() == ()


def test_register_home_exits_non_zero_when_a_stage_fails() -> None:
    class _FailingAgents:
        def register(self, definition: object) -> None:
            raise ValueError("registry rejected the definition")

    @dataclass
    class _BrokenRegistries:
        tools: ToolRegistry = field(default_factory=ToolRegistry)
        agents: _FailingAgents = field(default_factory=_FailingAgents)
        mission_types: object = None
        verifiers: object = None
        policy_rules: object = None

    with pytest.raises(SystemExit) as exit_info:
        register_home(cast(HomeRegistries, _BrokenRegistries()))
    assert exit_info.value.code == 1


def test_register_home_exits_non_zero_when_a_registry_is_missing() -> None:
    with pytest.raises(SystemExit) as exit_info:
        register_home(cast(HomeRegistries, SimpleNamespace()))
    assert exit_info.value.code == 1


def test_register_loaded_apps_exits_non_zero_on_a_failing_hook(tmp_path: Path) -> None:
    def _boom(registries: object) -> None:
        raise ValueError("hook failed")

    class _BoomModule:
        register_app = staticmethod(_boom)

    env = tmp_path / "env.example"
    env.write_text("ZOGO_A=1\n", encoding="utf-8")
    registry = AppRegistry()
    registry.register_definition(
        AppDefinition(
            manifest={
                "manifest_version": 1,
                "app_id": "boomapp",
                "display_name": "Boom",
                "description": "failing hook fixture",
                "modules": ["boom_mod"],
                "required_permissions": [],
                "storage_prefix": "boomapp/",
            },
            modules={"boom_mod": _BoomModule()},
            env_template=env,
        )
    )
    with pytest.raises(SystemExit) as exit_info:
        register_loaded_apps(registry, build_app_registries())
    assert exit_info.value.code == 1


def test_generic_loader_registers_home_with_no_core_file_importing_the_domain() -> None:
    """``home`` is discovered through the ``zogo.apps`` entry point alone.

    "Zero changed files under ``skeleton/packages/`` and ``skeleton/api/``" means loading and
    registering
    ``home`` needs no change to any core file: the assertion is the static complement, that no
    Python file in either tree imports the Home domain, exactly the H1 boundary.
    """
    registry = AppRegistry()
    result = load_apps(registry)
    assert result.ok, result.failures
    assert "home" in registry.app_ids()
    definition = registry.get_definition("home")
    assert definition is not None
    assert set(definition.modules) == HOME_MODULE_NAMES

    import_pattern = re.compile(r"^\s*(?:import|from)\s+(?:domains\.home|zogo_home)\b", re.M)
    for base in (ROOT / "skeleton" / "packages", ROOT / "skeleton" / "api"):
        for path in base.rglob("*.py"):
            assert not import_pattern.search(path.read_text(encoding="utf-8")), path
