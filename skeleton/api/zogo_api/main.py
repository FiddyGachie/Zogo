"""FastAPI application factory and startup checks (Requirements 3.4, 4.2, 7.5, 11.2 to 11.11).

``create_app`` is pure: it receives the validated settings, the auth adapter and optional startup
hooks, so tests need no database. ``create_app_from_env`` is the process entry
(``uvicorn zogo_api.main:create_app_from_env --factory``). It runs every startup check before
returning the app, so an invalid configuration exits before any port is bound.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager

from app_modules import composition_root_definitions
from fastapi import APIRouter, FastAPI
from mission_core.registry.tools import ToolRegistry
from platform_core.auth import AuthAdapter
from platform_core.auth.factory import build_auth_adapter
from platform_core.auth.local_test import (
    INSECURE_AUTH_MODE,
    EngineSubjectLookup,
    InsecureAuthModeError,
)
from platform_core.db import (
    AppEngines,
    DatabaseConfigError,
    create_engines,
    exit_if_role_privileged,
)
from platform_core.db.directory import SqlPlatformDirectory
from platform_core.registry import AppLoadResult, AppRegistry, load_registry
from platform_core.registry import exit_on_load_failures as _exit_on_load_failures
from platform_core.registry.bootstrap import COMPOSITION_ROOT_LABEL as COMPOSITION_ROOT_LABEL
from platform_core.registry.loader import Discover
from platform_core.request_context import PlatformDirectory
from platform_core.storage import InMemoryStorageAdapter, S3StorageAdapter, StorageAdapter
from policy.policy_startup import (
    NoStartupRules,
    StartupCheckReport,
    StartupRuleSource,
    policy_startup_checks,
)
from zogo_observability import configure_logging as configure_logging
from zogo_observability import configure_tracing, reset_tracing

from .app_registration import AppRegistries, build_app_registries, register_loaded_apps
from .dependencies import API_PREFIX as API_PREFIX
from .dependencies import create_authenticated_router
from .exception_handlers import register_exception_handlers
from .middleware import CorrelationMiddleware, OtelMiddleware
from .mission_wiring import wire_mission_services
from .readiness import ReadinessProbe, build_probe
from .routes import apps, health, me, missions, storage_test_router
from .settings import Settings, load_settings_or_exit, validate_app_settings_or_exit

StartupHook = Callable[[], None]

_logger = logging.getLogger("zogo_api.main")

OPENAPI_ENVIRONMENTS = frozenset({"local", "test"})


def create_api_router() -> APIRouter:
    """The versioned router. Later tasks add health, ``/me`` and app routes to it."""
    return APIRouter(prefix=API_PREFIX)


def create_app(
    settings: Settings,
    *,
    auth_adapter: AuthAdapter,
    startup_hooks: Sequence[StartupHook] = (),
    engines: AppEngines | None = None,
    directory: PlatformDirectory | None = None,
    registry: AppRegistry | None = None,
    load_result: AppLoadResult | None = None,
    registration_modules: Mapping[str, object] | None = None,
    storage: StorageAdapter | None = None,
    readiness_probe: ReadinessProbe | None = None,
    policy_startup: StartupCheckReport | None = None,
    app_registries: AppRegistries | None = None,
) -> FastAPI:
    """Build the application. ``startup_hooks`` run once when the server starts.

    ``registry`` and ``load_result`` come from ``load_app_registry`` (the loader outcome is kept
    on ``app.state.app_load_result`` for the readiness ``apps`` check). ``registration_modules``
    is the Module_Allowlist for ``POST /apps/registrations``, which is mounted only when
    ``settings.env`` is ``local`` or ``test`` and is absent (404) otherwise.
    """

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        for hook in startup_hooks:
            hook()
        try:
            yield
        finally:
            if settings.otel_exporter_otlp_endpoint:
                reset_tracing()  # flushes pending spans
            if engines is not None:
                engines.dispose()

    # The OpenAPI document is served only in local and test (R10.8); elsewhere it is a 404.
    openapi_url = f"{API_PREFIX}/openapi.json" if settings.env in OPENAPI_ENVIRONMENTS else None
    app = FastAPI(title="ZOGO API", version="0.0.0", lifespan=lifespan, openapi_url=openapi_url)
    app.state.settings = settings
    app.state.auth_adapter = auth_adapter
    app.state.engines = engines
    app.state.policy_startup = policy_startup
    if directory is None and engines is not None:
        directory = SqlPlatformDirectory(engines.platform)
    app.state.directory = directory
    app_registry = registry if registry is not None else AppRegistry()
    app.state.registry = app_registry
    app.state.app_load_result = (
        load_result if load_result is not None else AppLoadResult(tuple(app_registry.app_ids()), ())
    )
    app.state.app_registries = app_registries
    app.state.readiness_probe = (
        readiness_probe if readiness_probe is not None else build_probe(engines)
    )
    register_exception_handlers(app)
    public = create_api_router()
    public.include_router(health.build_router())
    app.include_router(public)
    authenticated = create_authenticated_router()
    authenticated.include_router(me.build_router())
    authenticated.include_router(apps.build_router())
    authenticated.include_router(missions.build_router())
    if settings.env in apps.REGISTRATION_ENVIRONMENTS:
        authenticated.include_router(apps.build_registration_router(registration_modules or {}))
    app.state.storage = storage
    if settings.env in storage_test_router.TEST_STORAGE_ENVIRONMENTS:
        authenticated.include_router(storage_test_router.build_router())
    module_stores: dict[str, dict[str, object]] = {}
    for registered_app_id in app_registry.app_ids():
        definition = app_registry.get_definition(registered_app_id)
        if definition is None:
            continue
        app_stores: dict[str, object] = {}
        for module_name, module in definition.modules.items():
            create_store = getattr(module, "create_store", None)
            if callable(create_store):
                app_stores[module_name] = create_store()
            build_router = getattr(module, "build_router", None)
            if callable(build_router):
                authenticated.include_router(build_router())
        if app_stores:
            module_stores[registered_app_id] = app_stores
    app.state.module_stores = module_stores
    app.include_router(authenticated)
    # The span middleware is added first so it sits inside the correlation middleware and can
    # read the correlation ID. It does nothing while tracing is not configured.
    app.add_middleware(OtelMiddleware)
    # Added last so it is the outermost layer: it wraps the framework error handling.
    app.add_middleware(CorrelationMiddleware)
    return app


def load_app_registry(*, discover: Discover | None = None) -> tuple[AppRegistry, AppLoadResult]:
    """Load every App_Definition: ``zogo.apps`` entry points first, then the Composition_Root.

    Shared with the worker through ``platform_core.registry.load_registry``. Every failure is
    collected, none stops the others (R8.12, R8.21).
    """
    return load_registry(composition_root_definitions(), discover=discover)


def exit_on_load_failures(result: AppLoadResult) -> None:
    """Log the distribution (or file path), entry point and errors of each failure, then exit 1."""
    _exit_on_load_failures(result, _logger)


def create_app_from_env() -> FastAPI:
    """Process entry: validate settings, apps, auth mode and the database role, build the app."""
    configure_logging()
    settings = load_settings_or_exit()
    configure_tracing(settings.otel_exporter_otlp_endpoint)

    registry, load_result = load_app_registry()
    exit_on_load_failures(load_result)
    app_ids = registry.app_ids()
    # After ``load_apps`` and before any port is bound: every loaded app registers its
    # components (Home: R1.7). A failed registration exits non-zero here.
    registries = register_loaded_apps(registry, build_app_registries(), logger=_logger)
    validate_app_settings_or_exit(app_ids, settings)
    try:
        engines = create_engines(os.environ, app_ids)
    except DatabaseConfigError as error:
        _logger.error("invalid database configuration: %s", error.variable)
        sys.exit(1)

    try:
        auth_adapter = build_auth_adapter(
            settings,
            subject_lookup=(
                EngineSubjectLookup(engines.platform)
                if settings.auth_mode == "local_test"
                else None
            ),
        )
    except InsecureAuthModeError:
        _logger.error("%s: local_test auth is not allowed in this environment", INSECURE_AUTH_MODE)
        engines.dispose()
        sys.exit(1)

    for engine in (engines.platform, *engines.apps.values()):
        with engine.connect() as conn:
            exit_if_role_privileged(conn)

    app = create_app(
        settings,
        auth_adapter=auth_adapter,
        engines=engines,
        registry=registry,
        load_result=load_result,
        storage=build_storage_adapter(settings),
        policy_startup=run_policy_startup_checks(
            settings, os.environ, registry=registries.tools
        ),
        app_registries=registries,
    )
    # create, read, cancel and reconcile need a database
    wire_mission_services(
        app, engines, terminal_hook_max_attempts=settings.terminal_hook_max_attempts
    )
    return app


def run_policy_startup_checks(
    settings: Settings,
    environ: Mapping[str, str],
    *,
    registry: ToolRegistry | None = None,
    rule_source: StartupRuleSource | None = None,
    mission_type_allowlists: Mapping[str, frozenset[tuple[str, str]]] | None = None,
) -> StartupCheckReport:
    """Policy self-checks (R25, R11.13), run before the first request or claim.

    Shared by the API and the Worker. No Tool is registered by the composition root yet and no
    process-wide rule source exists, so the defaults check nothing; domains pass both in.
    """
    return policy_startup_checks(
        registry if registry is not None else ToolRegistry(),
        rule_source if rule_source is not None else NoStartupRules(),
        settings,
        mission_type_allowlists=mission_type_allowlists,
        environ=environ,
    )


def build_storage_adapter(settings: Settings) -> StorageAdapter | None:
    """S3-compatible adapter when a bucket and region are configured.

    Without them, the in-memory fake in ``local`` and ``test`` and ``None`` elsewhere (no route
    uses storage in this spec outside those environments).
    """
    if settings.storage_bucket and settings.storage_region:
        return S3StorageAdapter(
            endpoint=settings.storage_endpoint,
            bucket=settings.storage_bucket,
            region=settings.storage_region,
            environ=os.environ,
        )
    if settings.env in storage_test_router.TEST_STORAGE_ENVIRONMENTS:
        return InMemoryStorageAdapter()
    return None
