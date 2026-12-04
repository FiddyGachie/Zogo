"""Alembic environment for the Status Desk tree (version table ``alembic_version_status_desk``).

Same rules as the root ``skeleton/migrations/env.py``:

* the connection URL is ``ZOGO_MIGRATION_DATABASE_URL`` only. It is never the application URL
  (``ZOGO_DATABASE_URL_STATUS_DESK``) because that role is created by this tree, and it is never
  read from ``alembic.ini``;
* ``ZOGO_MIGRATION_LOCK_TIMEOUT_MS`` and ``ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS`` are honoured;
* the optional role password comes from ``ZOGO_DB_PASSWORD_STATUS_DESK`` and reaches the revision
  through ``config.attributes``. It is never printed.

Run it after the root tree (it needs ``platform.current_tenant()`` and ``platform.current_app()``)::

    alembic -c apps/status-desk/domain/alembic.ini upgrade head
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import context
from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from platform_core.db.engine import DatabaseConfigError
from platform_core.db.migrations_support import (
    STATUS_DESK_PASSWORD_VARIABLES,
    describe_target,
    drop_roles_requested,
    migration_timeout_statements,
    read_status_desk_passwords,
    resolve_migration_url,
    sync_role_passwords,
)
from sqlalchemy import create_engine, pool, text

config = context.config

warn_if_skip_ignored("alembic (status-desk)")
load_project_dotenv(Path(__file__).resolve().parents[4])

target_metadata = None

SCHEMA = "app_status_desk"
VERSION_TABLE = "alembic_version_status_desk"
PASSWORD_VARIABLE = "ZOGO_DB_PASSWORD_STATUS_DESK"  # noqa: S105  (variable name, not a secret)

_password = os.environ.get(PASSWORD_VARIABLE, "")
# Only a non-blank password is handed to the revision; an empty one never becomes a login.
config.attributes["zogo_status_desk_password"] = _password if _password.strip() else ""
config.attributes["zogo_drop_roles"] = drop_roles_requested(os.environ)

_CREATE_VERSION_SCHEMA = f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"


def _database_url() -> str:
    """The migration URL from the environment only. Exits with a message naming the variable."""
    try:
        return resolve_migration_url(os.environ)
    except DatabaseConfigError as exc:
        message = f"alembic (status-desk): {exc} (set it in the repo-root .env or the environment)"
        raise SystemExit(message) from None


def run_migrations_offline() -> None:
    """Emit SQL without connecting. Passwords are never rendered."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table=VERSION_TABLE,
        version_table_schema=SCHEMA,
    )
    context.execute(_CREATE_VERSION_SCHEMA)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _database_url()
    print(f"alembic (status-desk): migration target {describe_target(url)}", file=sys.stderr)
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            try:
                timeouts = migration_timeout_statements(os.environ)
            except DatabaseConfigError as exc:
                raise SystemExit(f"alembic (status-desk): {exc}") from None
            for statement in timeouts:
                connection.execute(text(statement))
            # Alembic creates the version table before the first revision runs.
            connection.execute(text(_CREATE_VERSION_SCHEMA))
            connection.commit()
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                version_table=VERSION_TABLE,
                version_table_schema=SCHEMA,
            )
            with context.begin_transaction():
                context.run_migrations()
            # Same connection, every run: fixes a password set or changed after the last upgrade.
            connection.commit()
            applied = sync_role_passwords(
                connection,
                read_status_desk_passwords(os.environ),
                allowed_roles=tuple(STATUS_DESK_PASSWORD_VARIABLES),
            )
            connection.commit()
            for role in applied:
                print(
                    f"alembic (status-desk): login password applied for role {role}",
                    file=sys.stderr,
                )
            if not applied:
                print(
                    "alembic (status-desk): no role password applied (not set or role absent)",
                    file=sys.stderr,
                )
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
