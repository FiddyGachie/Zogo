"""Request-context dependencies and ``GET /api/v1/me`` with fakes (task 8.4).

No database: the directory is an in-memory fake.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID, uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from platform_core.auth import AuthFailure, Identity
from platform_core.db.directory import SqlPlatformDirectory
from platform_core.permissions import Permission, Role
from platform_core.request_context import RequestContext
from platform_core.tenant_resolution import Membership
from pydantic import BaseModel
from sqlalchemy import create_engine
from zogo_api.dependencies import create_authenticated_router, require
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT_A, TENANT_B = uuid4(), uuid4()
SETTINGS = load_settings(
    {
        "ZOGO_ENV": "test",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
    }
)


class FakeAuth:
    """Token ``subject`` authenticates as that subject; ``bad`` fails; ``down`` is unavailable."""

    async def authenticate(self, bearer_token: str) -> Identity:  # noqa: S105
        if bearer_token == "bad":  # noqa: S105
            raise AuthFailure("unauthenticated")
        if bearer_token == "down":  # noqa: S105
            raise AuthFailure("provider_unavailable")
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    def __init__(self) -> None:
        self.lookups: list[tuple[str, str]] = []
        self.members: dict[tuple[str, str], list[Membership]] = {
            ("zogo-local", "solo"): [Membership(TENANT_A, "Alpha", Role.OWNER)],
            ("zogo-local", "multi"): [
                Membership(TENANT_A, "Alpha", Role.MEMBER),
                Membership(TENANT_B, "Beta", Role.VIEWER),
            ],
            ("zogo-local", "viewer"): [Membership(TENANT_A, "Alpha", Role.VIEWER)],
        }
        self.apps: dict[UUID, list[str]] = {TENANT_A: ["cloud", "home"], TENANT_B: ["home"]}

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        self.lookups.append((issuer, subject))
        return self.members.get((issuer, subject), [])

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return self.apps.get(tenant_id, [])


class Payload(BaseModel):
    name: str = "x"


def make_client(directory: FakeDirectory | None = None) -> TestClient:
    app = create_app(SETTINGS, auth_adapter=FakeAuth(), directory=directory or FakeDirectory())
    router = create_authenticated_router()

    @router.post("/echo")
    async def echo(
        payload: Payload, ctx: Annotated[RequestContext, Depends(require(Permission.TENANT_READ))]
    ) -> dict[str, str]:
        return {"tenant_id": str(ctx.tenant_id), "name": payload.name}

    @router.get("/admin-only")
    async def admin_only(
        ctx: Annotated[RequestContext, Depends(require(Permission.APP_INSTALL))],
    ) -> dict[str, str]:
        return {"role": ctx.role.value}

    @router.get("/apps/{app_id}/ping")
    async def app_ping(
        app_id: str, ctx: Annotated[RequestContext, Depends(require(Permission.APP_READ))]
    ) -> dict[str, str | None]:
        return {"app_id": ctx.app_id}

    app.include_router(router)
    return TestClient(app)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def error_code(response_json: object) -> str:
    return ErrorEnvelope.model_validate(response_json).error.code


def test_me_returns_identity_tenant_role_and_apps() -> None:
    directory = FakeDirectory()
    response = make_client(directory).get(f"{API_PREFIX}/me", headers=auth("solo"))
    assert response.status_code == 200
    assert response.json() == {
        "issuer": "zogo-local",
        "subject": "solo",
        "tenant_id": str(TENANT_A),
        "tenant_name": "Alpha",
        "role": "owner",
        "apps": ["cloud", "home"],
    }
    assert directory.lookups == [("zogo-local", "solo")]


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "}],
)
def test_missing_or_malformed_bearer_is_401(headers: dict[str, str]) -> None:
    response = make_client().get(f"{API_PREFIX}/me", headers=headers)
    assert response.status_code == 401
    assert error_code(response.json()) == "unauthenticated"


def test_invalid_token_is_401_and_provider_outage_is_503() -> None:
    client = make_client()
    assert client.get(f"{API_PREFIX}/me", headers=auth("bad")).status_code == 401
    down = client.get(f"{API_PREFIX}/me", headers=auth("down"))
    assert down.status_code == 503
    assert error_code(down.json()) == "auth_provider_unavailable"


def test_unauthenticated_request_never_reaches_the_directory() -> None:
    directory = FakeDirectory()
    make_client(directory).get(f"{API_PREFIX}/me")
    assert directory.lookups == []


def test_identity_without_membership_is_403() -> None:
    response = make_client().get(f"{API_PREFIX}/me", headers=auth("stranger"))
    assert response.status_code == 403
    assert error_code(response.json()) == "no_membership"


def test_multiple_memberships_need_a_selector() -> None:
    client = make_client()
    no_selector = client.get(f"{API_PREFIX}/me", headers=auth("multi"))
    assert no_selector.status_code == 400
    assert error_code(no_selector.json()) == "tenant_selection_required"

    chosen = client.get(
        f"{API_PREFIX}/me", headers={**auth("multi"), "X-Zogo-Tenant": str(TENANT_B)}
    )
    assert chosen.status_code == 200
    assert chosen.json()["tenant_id"] == str(TENANT_B)
    assert chosen.json()["apps"] == ["home"]

    foreign = client.get(
        f"{API_PREFIX}/me", headers={**auth("multi"), "X-Zogo-Tenant": str(uuid4())}
    )
    assert foreign.status_code == 403
    assert error_code(foreign.json()) == "tenant_not_permitted"


def test_differing_tenant_id_in_query_is_rejected() -> None:
    response = make_client().get(
        f"{API_PREFIX}/me", params={"tenant_id": str(TENANT_B)}, headers=auth("solo")
    )
    assert response.status_code == 422
    assert error_code(response.json()) == "client_tenant_id_rejected"


def test_equal_tenant_id_in_query_is_allowed_and_ignored() -> None:
    response = make_client().get(
        f"{API_PREFIX}/me", params={"tenant_id": str(TENANT_A).upper()}, headers=auth("solo")
    )
    assert response.status_code == 200
    assert response.json()["tenant_id"] == str(TENANT_A)


@pytest.mark.parametrize(
    "body",
    [
        {"tenant_id": "not-a-uuid"},
        {"name": "x", "tenant_id": str(TENANT_B)},
        {"nested": [{"deep": {"tenant_id": str(TENANT_B)}}]},
    ],
)
def test_differing_tenant_id_in_json_body_is_rejected(body: dict[str, object]) -> None:
    response = make_client().post(f"{API_PREFIX}/echo", json=body, headers=auth("solo"))
    assert response.status_code == 422
    assert error_code(response.json()) == "client_tenant_id_rejected"


def test_body_without_tenant_id_reaches_the_handler() -> None:
    response = make_client().post(f"{API_PREFIX}/echo", json={"name": "ok"}, headers=auth("solo"))
    assert response.status_code == 200
    assert response.json() == {"tenant_id": str(TENANT_A), "name": "ok"}


def test_role_without_permission_is_403_forbidden() -> None:
    client = make_client()
    denied = client.get(f"{API_PREFIX}/admin-only", headers=auth("viewer"))
    assert denied.status_code == 403
    assert error_code(denied.json()) == "forbidden"
    assert client.get(f"{API_PREFIX}/admin-only", headers=auth("solo")).json() == {"role": "owner"}


def test_app_scoped_route_requires_installation() -> None:
    client = make_client()
    ok = client.get(f"{API_PREFIX}/apps/cloud/ping", headers=auth("solo"))
    assert ok.status_code == 200
    assert ok.json() == {"app_id": "cloud"}
    missing = client.get(f"{API_PREFIX}/apps/other/ping", headers=auth("solo"))
    assert missing.status_code == 404
    assert error_code(missing.json()) == "not_found"
    # Beta has only "home": "cloud" is not installed there.
    beta = client.get(
        f"{API_PREFIX}/apps/cloud/ping", headers={**auth("multi"), "X-Zogo-Tenant": str(TENANT_B)}
    )
    assert beta.status_code == 404


def test_global_require_auth_covers_every_authenticated_route() -> None:
    client = make_client()
    for path in ("/me", "/admin-only", "/apps/cloud/ping"):
        assert client.get(f"{API_PREFIX}{path}").status_code == 401
    assert client.post(f"{API_PREFIX}/echo", json={}).status_code == 401


def test_missing_directory_is_a_500_envelope() -> None:
    app = create_app(SETTINGS, auth_adapter=FakeAuth())
    response = TestClient(app, raise_server_exceptions=False).get(
        f"{API_PREFIX}/me", headers=auth("solo")
    )
    assert response.status_code == 500
    assert error_code(response.json()) == "internal_error"


def test_sql_directory_rejects_unknown_assumed_role() -> None:
    engine = create_engine("postgresql+psycopg://u:p@localhost/db")
    with pytest.raises(ValueError):
        SqlPlatformDirectory(engine, assume_role="postgres; DROP TABLE x")
    SqlPlatformDirectory(engine, assume_role="zogo_platform")
    engine.dispose()
