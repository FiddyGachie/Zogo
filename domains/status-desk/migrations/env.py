from __future__ import annotations

import os
from alembic import context
from sqlalchemy import engine_from_config, pool, text


config = context.config
target_metadata = None


def run_migrations_offline() -> None:
    url = os.environ.get("ZOGO_DATABASE_URL_STATUS_DESK") or config.get_main_option("sqlalchemy.url")
    context.configure(url=url, literal_binds=True, version_table="alembic_version_status_desk",
                      version_table_schema="app_status_desk")
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = (
        os.environ.get("ZOGO_DATABASE_URL_STATUS_DESK")
        or configuration.get("sqlalchemy.url")
        or os.environ["ZOGO_TEST_DATABASE_URL"]
    )
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS app_status_desk"))
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table="alembic_version_status_desk",
            version_table_schema="app_status_desk",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
