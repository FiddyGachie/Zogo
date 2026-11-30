"""Database tests for the SQL policy repositories (task 7.4). The USER runs them.

Needs ``ZOGO_TEST_ADMIN_DATABASE_URL`` and a migrated database. Everything runs in one
transaction that is rolled back.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.seed import constants
from policy.repositories import SqlPolicyDecisionSink, SqlPolicyRuleSource
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    try:
        yield eng
    finally:
        eng.dispose()


def test_rules_load_only_for_own_tenant_and_app_and_malformed_rows_are_skipped(
    engine: Engine,
) -> None:
    alpha, beta = constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID
    insert = text(
        "INSERT INTO platform.policy_rule (rule_id, tenant_id, app_id, approval_ttl_seconds, "
        "definition) VALUES (:r, :t, :a, :ttl, CAST(:d AS json))"
    )
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            good = '{"effect":"allow","tool_name":"t_tool","allow_self_approval":true}'
            rows = [
                (alpha, "cloud", 600, good),
                (alpha, "cloud", 600, '{"effect":"deny","tool_name":"t_tool"}'),
                (alpha, "home", 600, good),
                (beta, "cloud", 600, good),
            ]
            for tenant, app, ttl, definition in rows:
                conn.execute(
                    insert, {"r": uuid4(), "t": tenant, "a": app, "ttl": ttl, "d": definition}
                )
            session = Session(bind=conn)
            loaded = SqlPolicyRuleSource(session, alpha, "cloud").load_rules()
            assert len(loaded) == 1
            assert loaded[0].allow_self_approval is True
            assert loaded[0].approval_ttl_seconds == 600
            sink = SqlPolicyDecisionSink(session, alpha, "cloud")
            mission_id = uuid4()
            conn.exec_driver_sql("SET CONSTRAINTS ALL DEFERRED")
            sink.insert_decision(mission_id, None, {"actor_issuer": "i"}, "deny", "x", "1", "c")
        finally:
            trans.rollback()
