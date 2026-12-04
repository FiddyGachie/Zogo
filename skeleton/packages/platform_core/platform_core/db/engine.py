"""Engine factories for the platform role and for each app role.

Only ``platform_core.db`` constructs engines (design, layering rules). App handlers select the
engine from the routed ``app_id`` only, through ``AppEngines.for_app``. Per-app variable names come
from ``app_setting_names`` and are never spelled out here (Requirement 9.10).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from platform_core.apps.naming import app_setting_names

PLATFORM_DATABASE_URL_VARIABLE = "ZOGO_DATABASE_URL"
_DRIVER = "postgresql+psycopg"


class DatabaseConfigError(Exception):
    """A database setting is missing or invalid. Names the variable, never its value."""

    def __init__(self, variable: str, reason: str) -> None:
        super().__init__(f"{variable}: {reason}")
        self.variable = variable
        self.reason = reason


class UnknownAppError(LookupError):
    """No engine exists for the requested ``app_id``."""

    def __init__(self, app_id: str) -> None:
        super().__init__(f"no database engine for app_id {app_id!r}")
        self.app_id = app_id


def normalize_database_url(url: str, *, variable: str) -> str:
    """Return a SQLAlchemy URL string that uses the psycopg 3 driver.

    Accepts ``postgresql://`` and ``postgres://`` (the form used in ``.env.example``) and
    ``postgresql+psycopg://``. Any other scheme or driver is rejected. Errors name ``variable``
    only, so a password never reaches an exception message.
    """
    try:
        parsed = make_url(url.replace("postgres://", "postgresql://", 1))
    except Exception:
        raise DatabaseConfigError(variable, "is not a valid database URL") from None
    if parsed.drivername not in {"postgresql", _DRIVER}:
        raise DatabaseConfigError(variable, "must be a PostgreSQL URL")
    if not parsed.database:
        raise DatabaseConfigError(variable, "must name a database")
    return parsed.set(drivername=_DRIVER).render_as_string(hide_password=False)


def _read_url(environ: Mapping[str, str], variable: str) -> str:
    value = environ.get(variable, "").strip()
    if not value:
        raise DatabaseConfigError(variable, "is required and is not set")
    return normalize_database_url(value, variable=variable)


def create_engine_for_url(url: str, *, variable: str = "database url") -> Engine:
    """Create one pooled engine. ``pool_pre_ping`` keeps reused connections healthy."""
    return create_engine(
        normalize_database_url(url, variable=variable),
        pool_pre_ping=True,
        future=True,
    )


def create_platform_engine(environ: Mapping[str, str]) -> Engine:
    """Engine for the platform role, from ``ZOGO_DATABASE_URL``."""
    return create_engine_for_url(
        _read_url(environ, PLATFORM_DATABASE_URL_VARIABLE),
        variable=PLATFORM_DATABASE_URL_VARIABLE,
    )


@dataclass(frozen=True)
class AppEngines:
    """The platform engine plus one engine per discovered app, keyed by ``app_id``."""

    platform: Engine
    apps: Mapping[str, Engine]

    def for_app(self, app_id: str) -> Engine:
        """Return the engine bound to ``app_id``'s role. Unknown ids raise ``UnknownAppError``."""
        try:
            return self.apps[app_id]
        except KeyError:
            raise UnknownAppError(app_id) from None

    def dispose(self) -> None:
        """Close every pooled connection."""
        self.platform.dispose()
        for engine in self.apps.values():
            engine.dispose()


def create_engines(environ: Mapping[str, str], app_ids: Iterable[str]) -> AppEngines:
    """Build the platform engine and one engine for each app in ``app_ids``.

    Each app URL is read from the variable derived by ``app_setting_names``. A missing variable
    raises ``DatabaseConfigError`` naming it.
    """
    platform = create_platform_engine(environ)
    apps: dict[str, Engine] = {}
    try:
        for app_id in sorted(set(app_ids)):
            variable = app_setting_names(app_id).database_url
            apps[app_id] = create_engine_for_url(_read_url(environ, variable), variable=variable)
    except Exception:
        platform.dispose()
        for engine in apps.values():
            engine.dispose()
        raise
    return AppEngines(platform=platform, apps=apps)
