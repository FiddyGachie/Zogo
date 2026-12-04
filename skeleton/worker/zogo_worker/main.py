"""Mission worker entrypoint (Requirements 8.17, 16.1, 16.2, 16.3).

Startup does what the API does, in the same order and with the same shared code: load and validate
settings (including the poll interval and lease range and ``lease > 2 * poll``), load every
App_Definition through ``load_apps``, validate per-app variables, build one engine per app, and
refuse a privileged database role. Any failure exits non-zero before work starts.

Polling is the poller's job (``zogo_worker.poller``). The tenant of each claim comes from the
database: ``platform.due_missions`` returns it, so no tenant list is configured.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from app_modules import composition_root_definitions
from platform_core.db import (
    AppEngines,
    DatabaseConfigError,
    create_engines,
    exit_if_role_privileged,
)
from platform_core.registry import (
    AppLoadResult,
    AppRegistry,
    exit_on_load_failures,
    load_registry,
)
from platform_core.registry.loader import Discover
from policy.policy_startup import StartupCheckReport
from zogo_api.app_registration import AppRegistries, build_app_registries, register_loaded_apps
from zogo_api.main import run_policy_startup_checks
from zogo_api.settings import Settings, load_settings_or_exit, validate_app_settings_or_exit
from zogo_observability import configure_logging, configure_tracing, reset_tracing

from zogo_worker.dispatch_gateway import DispatchGateway, SqlDispatchGateway
from zogo_worker.poller import (
    Poller,
    RunnerAssembler,
    ShutdownFlag,
    heartbeat_interval_seconds,
    install_signal_handlers,
)
from zogo_worker.production import default_assembler, default_owner

_logger = logging.getLogger("zogo_worker.main")

RoleCheck = Callable[[AppEngines], None]


AssemblerFactory = Callable[["WorkerRuntime"], RunnerAssembler]
GatewayFactory = Callable[[AppEngines], DispatchGateway]


@dataclass(frozen=True)
class WorkerRuntime:
    """Everything a polling loop needs, built once at startup."""

    settings: Settings
    registry: AppRegistry
    load_result: AppLoadResult
    engines: AppEngines
    policy_startup: StartupCheckReport
    registries: AppRegistries


def default_assembler_factory(runtime: WorkerRuntime) -> RunnerAssembler:
    """Production assembler: per-claim leased sinks, policy and ``ActionExecutor`` (R27.9)."""

    return default_assembler(
        runtime.engines,
        runtime.settings,
        default_owner(),
        quarantined_rules=runtime.policy_startup.quarantined_rules,
    )


def exit_if_any_role_privileged(engines: AppEngines) -> None:
    """Connect once per engine and exit non-zero if any role is privileged (R4.x, R9.x)."""
    for engine in (engines.platform, *engines.apps.values()):
        with engine.connect() as conn:
            exit_if_role_privileged(conn)


def build_runtime(
    environ: Mapping[str, str] | None = None,
    *,
    discover: Discover | None = None,
    check_roles: RoleCheck = exit_if_any_role_privileged,
) -> WorkerRuntime:
    """Validate configuration, load apps and connect as the application roles.

    Exits with status 1 (``SystemExit``) on invalid settings, an app-loading failure, missing
    per-app variables, an invalid database configuration or a privileged role.
    """
    source = os.environ if environ is None else environ
    settings = load_settings_or_exit(source)
    configure_tracing(settings.otel_exporter_otlp_endpoint)

    registry, load_result = load_registry(composition_root_definitions(), discover=discover)
    exit_on_load_failures(load_result, _logger)
    # After ``load_apps`` and before the first claim: every loaded app registers its
    # components (Home: R1.7). A failed registration exits non-zero here.
    registries = register_loaded_apps(registry, build_app_registries(), logger=_logger)
    validate_app_settings_or_exit(registry.app_ids(), settings, source)
    try:
        engines = create_engines(source, registry.app_ids())
    except DatabaseConfigError as error:
        _logger.error("invalid database configuration: %s", error.variable)
        sys.exit(1)
    try:
        check_roles(engines)
    except BaseException:
        engines.dispose()
        raise
    # Before the first claim: approval self-check and TTL ceiling (R25.5, R11.13).
    try:
        report = run_policy_startup_checks(settings, source, registry=registries.tools)
    except BaseException:
        engines.dispose()
        raise
    return WorkerRuntime(
        settings, registry, load_result, engines, report, registries
    )


def build_poller(
    runtime: WorkerRuntime,
    assembler: RunnerAssembler,
    *,
    gateway: DispatchGateway | None = None,
    shutdown: ShutdownFlag | None = None,
    owner: str | None = None,
) -> Poller:
    """Poller over every loaded app. A lease not above twice the poll interval exits 1."""

    settings = runtime.settings
    try:
        return Poller(
            app_ids=runtime.registry.app_ids(),
            gateway=gateway or SqlDispatchGateway(runtime.engines),
            assembler=assembler,
            owner=owner or default_owner(),
            poll_interval_seconds=settings.worker_poll_interval_seconds,
            lease_seconds=settings.worker_lease_seconds,
            shutdown=shutdown,
        )
    except ValueError as error:
        _logger.error("invalid worker timing: %s", error)
        sys.exit(1)


def main(
    environ: Mapping[str, str] | None = None,
    *,
    discover: Discover | None = None,
    check_roles: RoleCheck = exit_if_any_role_privileged,
    assembler_factory: AssemblerFactory | None = None,
    gateway_factory: GatewayFactory | None = None,
    once: bool = False,
    handle_signals: bool = False,
) -> int:
    """Run the startup checks, then poll. Returns the process exit code.

    Without ``assembler_factory`` the worker only reports readiness and exits (the behaviour the
    platform readiness tests rely on); the console entry ``run`` passes
    ``default_assembler_factory``.
    ``once`` runs one bounded poll cycle.
    """
    runtime = build_runtime(environ, discover=discover, check_roles=check_roles)
    restore: Callable[[], None] | None = None
    try:
        _logger.info(
            "worker ready: apps=%s poll_interval_seconds=%d lease_seconds=%d",
            ",".join(runtime.registry.app_ids()),
            runtime.settings.worker_poll_interval_seconds,
            runtime.settings.worker_lease_seconds,
        )
        heartbeat_seconds = heartbeat_interval_seconds(runtime.settings.worker_lease_seconds)
        _logger.info(
            "mission worker polling ready: heartbeat_interval_seconds=%d",
            heartbeat_seconds,
        )
        if assembler_factory is not None:
            shutdown = ShutdownFlag()
            poller = build_poller(
                runtime,
                assembler_factory(runtime),
                gateway=gateway_factory(runtime.engines) if gateway_factory else None,
                shutdown=shutdown,
            )
            if handle_signals:
                restore = install_signal_handlers(shutdown)
            stats = poller.run(once=once)
            _logger.info(
                "worker stopped: claimed=%d released=%d kept_lease=%d failed=%d",
                stats.claimed,
                stats.released,
                stats.kept_lease,
                stats.failed,
            )
    finally:
        if restore is not None:
            restore()
        runtime.engines.dispose()
        if runtime.settings.otel_exporter_otlp_endpoint:
            reset_tracing()  # flushes pending spans
    return 0


def run(argv: Sequence[str] | None = None) -> None:
    """Console-script entry (``zogo-mission-worker``). ``--once`` runs one poll cycle."""
    parser = argparse.ArgumentParser(prog="zogo-mission-worker")
    parser.add_argument("--once", action="store_true", help="run one bounded poll cycle")
    args = parser.parse_args(argv)
    configure_logging()
    sys.exit(main(assembler_factory=default_assembler_factory, once=args.once, handle_signals=True))


if __name__ == "__main__":
    run()
