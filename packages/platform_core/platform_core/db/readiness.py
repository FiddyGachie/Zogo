"""Database and migration readiness probes (Requirements 10.2 to 10.4).

The probe answers two questions with plain booleans and never returns exception text:
does the platform role get an answer to ``SELECT 1`` in time, and does the Alembic version table
hold exactly the head revision found in the migration script directory. The platform role reads
the version table through the narrow grant added by migration ``platform_0002``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, text

DEFAULT_TIMEOUT_SECONDS: Final = 2.0

_logger = logging.getLogger("platform_core.db.readiness")

HeadProvider = Callable[[], str]


@dataclass(frozen=True)
class DatabaseReadiness:
    database: bool
    migrations: bool


def script_directory_head(script_location: Path) -> str:
    """The single head revision of the Alembic script directory (offline, no database)."""
    config = Config()
    config.set_main_option("script_location", str(script_location))
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise RuntimeError("migration script directory does not have exactly one head")
    return heads[0]


def head_provider_for(script_location: Path) -> HeadProvider:
    """A provider that reads the head once and caches it. Raises when the directory is unusable."""
    cached: list[str] = []

    def provider() -> str:
        if not cached:
            cached.append(script_directory_head(script_location))
        return cached[0]

    return provider


class SqlReadinessProbe:
    """Runs ``SELECT 1`` then compares the stored revision with the script directory head."""

    def __init__(
        self,
        engine: Engine | None,
        head_provider: HeadProvider,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._engine = engine
        self._head_provider = head_provider
        self._timeout_ms = int(timeout_seconds * 1000)

    def __call__(self) -> DatabaseReadiness:
        if self._engine is None:
            return DatabaseReadiness(database=False, migrations=False)
        try:
            with self._engine.connect() as conn:
                # Server-side bound so a slow statement cannot hold the connection past the budget.
                conn.execute(
                    text("SELECT set_config('statement_timeout', :ms, true)"),
                    {"ms": str(self._timeout_ms)},
                )
                conn.execute(text("SELECT 1"))
                return DatabaseReadiness(database=True, migrations=self._migrations_ok(conn))
        except Exception as error:
            _logger.warning("readiness database check failed: %s", type(error).__name__)
            return DatabaseReadiness(database=False, migrations=False)

    def _migrations_ok(self, conn: Connection) -> bool:
        try:
            head = self._head_provider()
            rows = (
                conn.execute(text("SELECT version_num FROM zogo_migrations.alembic_version"))
                .scalars()
                .all()
            )
        except Exception as error:
            _logger.warning("readiness migration check failed: %s", type(error).__name__)
            return False
        return list(rows) == [head]
