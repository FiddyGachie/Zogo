"""Readiness against a real database (task 13.1).

``ZOGO_TEST_DATABASE_URL`` is the platform role (``zogo_platform``) URL. The grant round trip
also needs ``ZOGO_TEST_ADMIN_DATABASE_URL`` and only moves between ``platform_0001`` and head: it
does not drop any schema or data. Missing variables fail the test naming the variable.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from platform_core.db import create_engine_for_url
from platform_core.db.engine import normalize_database_url
from platform_core.db.readiness import (
    DatabaseReadiness,
    SqlReadinessProbe,
    head_provider_for,
)
from sqlalchemy import Engine, text
from zogo_api.readiness import MIGRATIONS_DIR

from tests.integration_support import alembic_must_succeed, create_test_engine, migrate_and_seed

pytestmark = pytest.mark.integration


@pytest.fixture
def platform_engine() -> Iterator[Engine]:
    engine = create_engine_for_url(
        os.environ["ZOGO_TEST_DATABASE_URL"], variable="ZOGO_TEST_DATABASE_URL"
    )
    try:
        yield engine
    finally:
        engine.dispose()


def test_ready_at_head(platform_engine: Engine) -> None:
    probe = SqlReadinessProbe(platform_engine, head_provider_for(MIGRATIONS_DIR))
    assert probe() == DatabaseReadiness(database=True, migrations=True)


def test_stale_head_reports_migrations_fail(platform_engine: Engine) -> None:
    probe = SqlReadinessProbe(platform_engine, lambda: "platform_9999")
    assert probe() == DatabaseReadiness(database=True, migrations=False)


def test_unreachable_database_reports_database_fail() -> None:
    engine = create_engine_for_url(
        "postgresql://nobody:nopass@127.0.0.1:1/none?connect_timeout=1",
        variable="unreachable",
    )
    try:
        probe = SqlReadinessProbe(engine, head_provider_for(MIGRATIONS_DIR))
        assert probe() == DatabaseReadiness(database=False, migrations=False)
    finally:
        engine.dispose()


def test_platform_role_can_read_only_the_revision_column(platform_engine: Engine) -> None:
    with platform_engine.connect() as conn:
        assert conn.execute(
            text(
                "SELECT has_column_privilege("
                "'zogo_platform', 'zogo_migrations.alembic_version', 'version_num', 'SELECT')"
            )
        ).scalar_one()
        assert not conn.execute(
            text(
                "SELECT has_table_privilege('zogo_platform', 'zogo_migrations.alembic_version', "
                "'INSERT,UPDATE,DELETE,TRUNCATE')"
            )
        ).scalar_one()


# Two Alembic runs plus a reseed over a pooler: longer than the directory default (300 s), but
# below the 600 s Alembic limit x 2 so a stuck lock fails the test, not the whole session.
@pytest.mark.timeout(1500, method="thread")
@pytest.mark.migration_roundtrip
def test_grant_migration_round_trip() -> None:
    url = os.environ.get("ZOGO_TEST_ADMIN_DATABASE_URL", "").strip()
    if not url:
        pytest.fail("ZOGO_TEST_ADMIN_DATABASE_URL is not set", pytrace=False)
    admin = create_test_engine(
        normalize_database_url(url, variable="ZOGO_TEST_ADMIN_DATABASE_URL"),
        hide_parameters=True,
    )
    query = text(
        "SELECT has_schema_privilege('zogo_platform', 'zogo_migrations', 'USAGE'), "
        "has_column_privilege('zogo_platform', 'zogo_migrations.alembic_version', "
        "'version_num', 'SELECT')"
    )
    try:
        alembic_must_succeed("downgrade", "platform_0001")
        with admin.connect() as conn:
            assert tuple(conn.execute(query).one()) == (False, False)
        alembic_must_succeed("upgrade", "head")
        with admin.connect() as conn:
            assert tuple(conn.execute(query).one()) == (True, True)
    finally:
        migrate_and_seed()  # leave the database at head with the demo seed, even after a failure
        admin.dispose()
