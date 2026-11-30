"""Process-startup app loading shared by the API and the worker (Requirements 8.12, 8.17, 16.2).

Both processes load App_Definitions through the same path: ``zogo.apps`` entry points first, then
the Composition_Root definitions the process passes in. Every failure is collected, none stops
the others.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable

from platform_core.registry.loader import AppLoadResult, Discover, LoadFailure, load_apps
from platform_core.registry.manifest import ManifestError
from platform_core.registry.registry import AppDefinition, AppRegistry

COMPOSITION_ROOT_LABEL = "services/api/app_modules.py"

_default_logger = logging.getLogger("platform_core.registry.bootstrap")


def load_registry(
    composition_root: Iterable[AppDefinition],
    *,
    discover: Discover | None = None,
) -> tuple[AppRegistry, AppLoadResult]:
    """Load entry-point apps, then ``composition_root`` definitions, into a new registry."""
    registry = AppRegistry()
    result = load_apps(registry) if discover is None else load_apps(registry, discover=discover)
    loaded = list(result.loaded)
    failures = list(result.failures)
    for index, definition in enumerate(composition_root):
        label = f"definition[{index}]"
        try:
            loaded.append(registry.register_definition(definition).app_id)
        except ManifestError as error:
            failures.append(
                LoadFailure(
                    COMPOSITION_ROOT_LABEL, label, (f"{error.code}: {', '.join(error.details)}",)
                )
            )
    return registry, AppLoadResult(tuple(loaded), tuple(failures))


def exit_on_load_failures(result: AppLoadResult, logger: logging.Logger | None = None) -> None:
    """Log the distribution (or file path), entry point and errors of each failure, then exit 1."""
    if result.ok:
        return
    log = logger or _default_logger
    for failure in result.failures:
        log.error(
            "app load failed: distribution=%s entry_point=%s errors=%s",
            failure.distribution,
            failure.entry_point,
            "; ".join(failure.errors),
        )
    sys.exit(1)
