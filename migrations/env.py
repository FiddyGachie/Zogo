"""Alembic environment.

Reads ``ZOGO_MIGRATION_DATABASE_URL`` (never ``alembic.ini``) and the role passwords from
``ZOGO_DB_PASSWORD_*``. The version table lives in the dedicated schema ``zogo_migrations`` so the
migration never touches ``public`` or any other provider-managed schema.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from platform_core.db.engine import DatabaseConfigError
from platform_core.db.migrations_support import (
    ROLE_PASSWORD_VARIABLES,
    VERSION_TABLE_SCHEMA,
    describe_target,
    drop_roles_requested,
    migration_timeout_statements,
    read_role_passwords,
    resolve_migration_url,
    sync_role_passwords,
)
from sqlalchemy import create_engine, pool, text

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

warn_if_skip_ignored("alembic")
load_project_dotenv(Path(__file__).resolve().parent.parent)

target_metadata = None

# Applied by ``run_migrations_online`` after every run (also when already at head), never by a
# revision and never in offline mode. Blank values are dropped by ``read_role_passwords``.
_ROLE_PASSWORDS = read_role_passwords(os.environ)
config.attributes["zogo_drop_roles"] = drop_roles_requested(os.environ)

_CREATE_VERSION_SCHEMA = f"CREATE SCHEMA IF NOT EXISTS {VERSION_TABLE_SCHEMA}"


def _database_url() -> str:
    """The migration URL from the environment only. Exits with a message naming the variable."""
    try:
        return resolve_migration_url(os.environ)
    except DatabaseConfigError as exc:
        message = f"alembic: {exc} (set it in the repo-root .env or the environment)"
        raise SystemExit(message) from None


def run_migrations_offline() -> None:
    """Emit SQL without connecting. Passwords are never rendered."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=VERSION_TABLE_SCHEMA,
    )
    context.execute(_CREATE_VERSION_SCHEMA)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _database_url()
    print(f"alembic: migration target {describe_target(url)}", file=sys.stderr)
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            # Fail fast with a clear error instead of waiting for ever on a lock held elsewhere.
            try:
                timeouts = migration_timeout_statements(os.environ)
            except DatabaseConfigError as exc:
                raise SystemExit(f"alembic: {exc}") from None
            for statement in timeouts:
                connection.execute(text(statement))
            connection.execute(text(_CREATE_VERSION_SCHEMA))
            connection.commit()
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                version_table_schema=VERSION_TABLE_SCHEMA,
            )
            with context.begin_transaction():
                context.run_migrations()
            # Same connection, every run: fixes passwords set or changed after the last upgrade.
            connection.commit()
            applied = sync_role_passwords(
                connection, _ROLE_PASSWORDS, allowed_roles=tuple(ROLE_PASSWORD_VARIABLES)
            )
            connection.commit()
            for role in applied:
                print(f"alembic: login password applied for role {role}", file=sys.stderr)
            if not applied:
                print(
                    "alembic: no role passwords applied (none set or roles absent)", file=sys.stderr
                )
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
