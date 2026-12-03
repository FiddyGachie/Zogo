"""Generic app-registration startup wiring, shared by the API and the Worker (R1.7).

An app that was loaded through ``load_apps`` reaches its registration hook through its
App_Definition: every module object may expose a callable ``register_app``, the startup collects
the distinct hooks per app (by identity, so several modules may expose the same function) and
calls each once with the process registries. Nothing here imports an app package, so the H1
import boundary holds.

``AppRegistries`` holds the two real registries (mission-core ``ToolRegistry``,
agent-runtime ``AgentRegistry``) plus three startup collectors for the components whose core
interfaces are constructor- or mapping-based (Mission_Types and required rules, Verifiers,
default policy rules). The collectors are plain, typed containers; later tasks pass
``catalog()``/``rule_registry()``/``to_mapping()``/``rules()`` into the mission wiring, the
assembler and the policy self-check.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import cast

from agent_runtime.registry import AgentRegistry
from mission_core.registry.tools import ToolRegistry
from mission_core.services.mission_catalog import MissionTypeSpec, StaticMissionCatalog
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.verification_engine import RuleSpec, Verifier
from platform_core.registry import AppRegistry
from policy.evaluator import PolicyRule

_logger = logging.getLogger("zogo_api.app_registration")

APP_REGISTRATION_FAILED = "app_registration_failed"

AppRegistrationHook = Callable[[object], object]


@dataclass
class MissionTypeCollector:
    """Startup sink for Mission_Types and their required Verification_Rules."""

    _specs: dict[tuple[str, str], MissionTypeSpec] = field(default_factory=dict)
    _rules: dict[tuple[str, str], tuple[RuleSpec, ...]] = field(default_factory=dict)

    def add(self, spec: MissionTypeSpec) -> None:
        key = (spec.app_id, spec.mission_type)
        if key in self._specs:
            raise ValueError("duplicate mission type")
        self._specs[key] = spec

    def add_rules(self, app_id: str, mission_type: str, rules: Iterable[RuleSpec]) -> None:
        key = (app_id, mission_type)
        if key in self._rules:
            raise ValueError("duplicate required rules")
        self._rules[key] = tuple(rules)

    def catalog(self) -> StaticMissionCatalog:
        return StaticMissionCatalog(self._specs.values())

    def rule_registry(self) -> MissionTypeRuleRegistry:
        return MissionTypeRuleRegistry(self._rules)


@dataclass
class VerifierCollector:
    """Startup sink for Verifiers by Verification_Rule verifier name."""

    _verifiers: dict[str, Verifier] = field(default_factory=dict)

    def add(self, name: str, verifier: Verifier) -> None:
        if name in self._verifiers:
            raise ValueError("duplicate verifier")
        self._verifiers[name] = verifier

    def to_mapping(self) -> dict[str, Verifier]:
        return dict(self._verifiers)


@dataclass
class PolicyRuleCollector:
    """Startup sink for default policy rules."""

    _rules: dict[tuple[str, str], PolicyRule] = field(default_factory=dict)

    def add(self, rule: PolicyRule) -> None:
        key = (rule.app_id, rule.rule_id)
        if key in self._rules:
            raise ValueError("duplicate policy rule")
        self._rules[key] = rule

    def rules(self) -> tuple[PolicyRule, ...]:
        return tuple(self._rules[key] for key in sorted(self._rules))


@dataclass
class AppRegistries:
    """The five process registries an app's ``register_app`` hook receives."""

    tools: ToolRegistry = field(default_factory=ToolRegistry)
    agents: AgentRegistry = field(default_factory=AgentRegistry)
    mission_types: MissionTypeCollector = field(default_factory=MissionTypeCollector)
    verifiers: VerifierCollector = field(default_factory=VerifierCollector)
    policy_rules: PolicyRuleCollector = field(default_factory=PolicyRuleCollector)


def build_app_registries() -> AppRegistries:
    """Empty registries: deny-by-default until an app registers its components."""
    return AppRegistries()


def register_loaded_apps(
    app_registry: AppRegistry,
    registries: AppRegistries,
    *,
    logger: logging.Logger | None = None,
) -> AppRegistries:
    """Call every loaded app's distinct ``register_app`` hook once, then return the registries.

    A hook that exits (``register_home`` exits non-zero on failure) propagates, so the process
    stops before a port is bound or a claim is made. Any other hook failure logs
    ``app_registration_failed`` with the app id and exits with status 1.
    """
    log = logger if logger is not None else _logger
    for app_id in app_registry.app_ids():
        definition = app_registry.get_definition(app_id)
        if definition is None:
            continue
        seen: set[int] = set()
        for module in definition.modules.values():
            hook = getattr(module, "register_app", None)
            if not callable(hook) or id(hook) in seen:
                continue
            seen.add(id(hook))
            log.info("app registration: app=%s", app_id)
            try:
                cast(AppRegistrationHook, hook)(registries)
            except SystemExit:
                raise
            except Exception:
                log.exception("%s: app=%s", APP_REGISTRATION_FAILED, app_id)
                sys.exit(1)
    return registries
