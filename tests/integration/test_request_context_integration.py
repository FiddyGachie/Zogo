"""Integration tests for the SQL platform directory and ``/me`` (task 8.4).

Run against a MIGRATED and SEEDED database (``alembic upgrade head`` and ``zogo.scripts.seed``).
They need ``ZOGO_TEST_ADMIN_DATABASE_URL``, the migration role URL. The directory connects as that
role and runs ``SET LOCAL ROLE zogo_platform`` inside each transaction, which works through a
session pooler because the roles are NOLOGIN. All catalog SQL casts to text.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.db.directory import SqlPlatformDirectory
from platform_core.db.engine import normalize_database_url
from platform_core.permissions import Role
from platform_core.seed import constants
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

from tests.integration_support import create_test_engine

pytestmark = pytest.mark.integration


def _require(variable: str) -> str:
    value = os.environ.get(variable, "").strip()
    if not value:
        pytest.fail(f"{variable} is not set; these integration tests require it", pytrace=False)
    return value


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = _require("ZOGO_TEST_ADMIN_DATABASE_URL")
    eng = create_test_engine(
        normalize_database_url(url, variable="ZOGO_TEST_ADMIN_DATABASE_URL"),
        hide_parameters=True,
    )
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture(scope="module")
def directory(engine: Engine) -> SqlPlatformDirectory:
    with engine.connect() as conn:
        seeded = conn.execute(
            text("SELECT to_regprocedure('platform.memberships_for_subject(text, text)')::text")
        ).scalar_one()
    if seeded is None:
        pytest.fail("migrate and seed the database first", pytrace=False)
    return SqlPlatformDirectory(engine, assume_role="zogo_platform")


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer=constants.LOCAL_ISSUER)


def test_memberships_for_seeded_identity(directory: SqlPlatformDirectory) -> None:
    alice = directory.memberships(constants.LOCAL_ISSUER, "alice")
    assert [(m.tenant_id, m.role) for m in alice] == [(constants.TENANT_ALPHA_ID, Role.OWNER)]
    expected_name = next(t.name for t in constants.TENANTS if t.id == constants.TENANT_ALPHA_ID)
    assert alice[0].tenant_name == expected_name


def test_dave_holds_two_memberships_and_unknown_key_none(directory: SqlPlatformDirectory) -> None:
    dave = directory.memberships(constants.LOCAL_ISSUER, "dave")
    assert {m.tenant_id for m in dave} == {constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID}
    assert directory.memberships(constants.LOCAL_ISSUER, f"nobody-{uuid4().hex}") == []
    assert directory.memberships("https://idp.example", "alice") == []


def test_installed_apps_are_tenant_scoped(directory: SqlPlatformDirectory) -> None:
    expected = {
        tenant.id: sorted(i.app_id for i in constants.INSTALLATIONS if i.tenant_id == tenant.id)
        for tenant in constants.TENANTS
    }
    for tenant_id, apps in expected.items():
        assert list(directory.installed_apps(tenant_id)) == apps
    assert directory.installed_apps(uuid4()) == []


def test_role_switch_does_not_outlive_the_transaction(
    directory: SqlPlatformDirectory, engine: Engine
) -> None:
    directory.memberships(constants.LOCAL_ISSUER, "alice")
    with engine.connect() as conn:
        user = conn.execute(text("SELECT current_user::text")).scalar_one()
    assert user != "zogo_platform"


def test_identity_lookup_role_cannot_read_installations(engine: Engine) -> None:
    with pytest.raises(DBAPIError) as caught, engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE zogo_identity_lookup"))
        conn.execute(text("SELECT count(*) FROM platform.app_installation"))
    assert getattr(caught.value.orig, "sqlstate", None) == "42501"


def test_me_end_to_end_with_sql_directory(directory: SqlPlatformDirectory) -> None:
    app = create_app(
        load_settings(
            {
                "ZOGO_ENV": "test",
                "ZOGO_AUTH_MODE": "local_test",
                "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
            }
        ),
        auth_adapter=_Auth(),
        directory=directory,
    )
    client = TestClient(app)
    alice = client.get(f"{API_PREFIX}/me", headers={"Authorization": "Bearer alice"})
    assert alice.status_code == 200
    body = alice.json()
    assert body["tenant_id"] == str(constants.TENANT_ALPHA_ID)
    assert body["role"] == "owner"
    assert body["issuer"] == constants.LOCAL_ISSUER
    assert body["apps"] == sorted(
        i.app_id for i in constants.INSTALLATIONS if i.tenant_id == constants.TENANT_ALPHA_ID
    )

    dave = client.get(f"{API_PREFIX}/me", headers={"Authorization": "Bearer dave"})
    assert dave.json()["error"]["code"] == "tenant_selection_required"
    beta = client.get(
        f"{API_PREFIX}/me",
        headers={"Authorization": "Bearer dave", "X-Zogo-Tenant": str(constants.TENANT_BETA_ID)},
    )
    assert beta.status_code == 200
    assert beta.json()["tenant_id"] == str(constants.TENANT_BETA_ID)

    stranger = client.get(f"{API_PREFIX}/me", headers={"Authorization": "Bearer nobody"})
    assert stranger.status_code == 403
    assert stranger.json()["error"]["code"] == "no_membership"
