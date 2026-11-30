"""Live registry test: every ``tenant_id`` table in the database has a negative test (R6.6).

Run against a MIGRATED database. It needs ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role
URL). It only reads the catalog, so it works through a session pooler. It makes no change.
"""

from __future__ import annotations

import os

import pytest
from platform_core.db.engine import normalize_database_url
from sqlalchemy import text

from tests.integration_support import create_test_engine
from tests.tenant_registry import (
    NEGATIVE_TESTS,
    TENANT_SCHEMAS,
    check_registered_tests,
    describe_missing,
    find_unregistered,
)

pytestmark = pytest.mark.integration

# Catalog values are cast to text so no driver or operator ambiguity arises ("char", name).
_TENANT_TABLES = text(
    """
    SELECT n.nspname::text AS schema_name, c.relname::text AS table_name
    FROM pg_catalog.pg_attribute AS a
    JOIN pg_catalog.pg_class AS c ON c.oid = a.attrelid
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE a.attname::text = 'tenant_id'
      AND NOT a.attisdropped
      AND a.attnum > 0
      AND c.relkind::text IN ('r', 'p')
      AND NOT c.relispartition
      AND n.nspname::text = ANY(:schemas)
    ORDER BY 1, 2
    """
)


def _live_tenant_tables() -> frozenset[str]:
    variable = "ZOGO_TEST_ADMIN_DATABASE_URL"
    url = os.environ.get(variable, "").strip()
    if not url:
        pytest.fail(f"{variable} is not set; this integration test requires it", pytrace=False)
    engine = create_test_engine(
        normalize_database_url(url, variable=variable), hide_parameters=True
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(_TENANT_TABLES, {"schemas": list(TENANT_SCHEMAS)}).all()
            conn.rollback()
    finally:
        engine.dispose()
    return frozenset(f"{schema}.{table}" for schema, table in rows)


def test_every_live_tenant_id_table_has_a_registered_negative_test() -> None:
    live = _live_tenant_tables()
    assert live, "no tenant_id tables found; is the database migrated?"
    missing = find_unregistered(live, NEGATIVE_TESTS)
    assert not missing, describe_missing(missing)


def test_registered_tables_exist_in_the_database() -> None:
    stale = sorted(set(NEGATIVE_TESTS) - _live_tenant_tables())
    assert not stale, f"registered tables with no tenant_id column in the database: {stale}"


def test_registered_negative_tests_exist() -> None:
    assert check_registered_tests(NEGATIVE_TESTS) == []
