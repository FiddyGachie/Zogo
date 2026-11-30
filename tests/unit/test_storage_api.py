"""Storage service rules and the test-only router (task 11.2). No database, no network."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Literal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from platform_core.storage import (
    InMemoryStorageAdapter,
    ObjectTooLargeError,
    PutResult,
    StorageUnavailable,
    put_object,
)
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import create_app
from zogo_api.settings import Settings, load_settings

TENANT_A, TENANT_B = uuid4(), uuid4()
DB_URL = "postgresql://user:password1@localhost:5432/zogo"
PRODUCTION_ENV = {
    "ZOGO_ENV": "production",
    "ZOGO_AUTH_MODE": "oidc",
    "ZOGO_OIDC_ISSUER": "https://issuer.example",
    "ZOGO_OIDC_AUDIENCE": "zogo",
    "ZOGO_DATABASE_URL": "postgresql://user:long-password-1@localhost:5432/zogo",
}
OBJECT = "/api/v1/_test/storage/cloud/object"
SIGNED = "/api/v1/_test/storage/cloud/signed-url"


def settings_for(env: str, max_bytes: int | None = None) -> Settings:
    extra = {} if max_bytes is None else {"ZOGO_STORAGE_MAX_OBJECT_BYTES": str(max_bytes)}
    if env in {"local", "test"}:
        return load_settings(
            {
                "ZOGO_ENV": env,
                "ZOGO_AUTH_MODE": "local_test",
                "ZOGO_DATABASE_URL": DB_URL,
                **extra,
            }
        )
    return load_settings({**PRODUCTION_ENV, "ZOGO_ENV": env, **extra})


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    def __init__(self) -> None:
        self.members = {
            "alice": [Membership(TENANT_A, "Alpha", Role.MEMBER)],
            "viewer": [Membership(TENANT_A, "Alpha", Role.VIEWER)],
            "bob": [Membership(TENANT_B, "Beta", Role.MEMBER)],
        }
        self.apps: dict[UUID, list[str]] = {TENANT_A: ["cloud"], TENANT_B: ["cloud"]}

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        return self.members.get(subject, [])

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return self.apps.get(tenant_id, [])


class FailingStorage:
    """Adapter whose every call fails like an unreachable endpoint."""

    def put(
        self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str
    ) -> PutResult:
        raise StorageUnavailable

    def get(self, ctx: RequestContext, relative_key: str) -> bytes:
        raise StorageUnavailable

    def delete(self, ctx: RequestContext, relative_key: str) -> None:
        raise StorageUnavailable

    def signed_url(
        self,
        ctx: RequestContext,
        relative_key: str,
        method: Literal["GET", "PUT"],
        expires_seconds: int,
    ) -> str:
        raise StorageUnavailable


class CountingStorage(InMemoryStorageAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.puts = 0

    def put(
        self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str
    ) -> PutResult:
        self.puts += 1
        return super().put(ctx, relative_key, data, content_type)


def make_client(
    env: str = "test",
    storage: InMemoryStorageAdapter | FailingStorage | None = None,
    max_bytes: int | None = None,
) -> TestClient:
    app = create_app(
        settings_for(env, max_bytes),
        auth_adapter=FakeAuth(),
        directory=FakeDirectory(),
        storage=storage if storage is not None else InMemoryStorageAdapter(),
    )
    return TestClient(app)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def code_of(response_json: object) -> str:
    return ErrorEnvelope.model_validate(response_json).error.code


# ------------------------------------------------------------------ service rules


def test_put_object_rejects_oversize_before_writing() -> None:
    storage = CountingStorage()
    ctx = RequestContext("alice", "zogo-local", TENANT_A, "Alpha", "cloud", Role.MEMBER, "c")
    with pytest.raises(ObjectTooLargeError):
        put_object(storage, ctx, "k", b"123456", "text/plain", max_bytes=5)
    assert storage.puts == 0
    result = put_object(storage, ctx, "k", b"12345", "text/plain", max_bytes=5)
    assert result.size == 5 and storage.puts == 1


# ------------------------------------------------------------------ router behaviour


def test_put_get_delete_round_trip_with_checksum() -> None:
    client = make_client()
    data = b"\x00binary\xff payload"
    put = client.put(OBJECT, params={"key": "docs/a.bin"}, content=data, headers=auth("alice"))
    assert put.status_code == 201
    assert put.json() == {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    got = client.get(OBJECT, params={"key": "docs/a.bin"}, headers=auth("alice"))
    assert got.status_code == 200 and got.content == data
    assert (
        client.delete(OBJECT, params={"key": "docs/a.bin"}, headers=auth("alice")).status_code
        == 204
    )
    missing = client.get(OBJECT, params={"key": "docs/a.bin"}, headers=auth("alice"))
    assert missing.status_code == 404 and code_of(missing.json()) == "not_found"


def test_absent_key_is_404_identical_to_unknown_route() -> None:
    client = make_client()
    absent = client.get(OBJECT, params={"key": "nope"}, headers=auth("alice"))
    unknown = client.get("/api/v1/does-not-exist", headers=auth("alice"))
    assert absent.status_code == unknown.status_code == 404
    assert absent.json()["error"]["code"] == unknown.json()["error"]["code"] == "not_found"
    assert absent.json()["error"]["message"] == unknown.json()["error"]["message"]


@pytest.mark.parametrize("key", ["../x", "a/../b", "/abs", "a\\b", "", "k" * 513])
def test_invalid_key_is_422_without_echo(key: str) -> None:
    client = make_client()
    for response in (
        client.put(OBJECT, params={"key": key}, content=b"x", headers=auth("alice")),
        client.get(OBJECT, params={"key": key}, headers=auth("alice")),
    ):
        assert response.status_code == 422
        assert code_of(response.json()) == "invalid_storage_key"
        if len(key) > 4:
            assert key not in response.text


def test_oversize_body_is_413_and_writes_nothing() -> None:
    storage = CountingStorage()
    client = make_client(storage=storage, max_bytes=10)
    response = client.put(OBJECT, params={"key": "big"}, content=b"x" * 11, headers=auth("alice"))
    assert response.status_code == 413 and code_of(response.json()) == "payload_too_large"
    assert storage.puts == 0
    ok = client.put(OBJECT, params={"key": "ok"}, content=b"x" * 10, headers=auth("alice"))
    assert ok.status_code == 201 and storage.puts == 1


def test_storage_unavailable_is_503_with_no_endpoint() -> None:
    client = make_client(storage=FailingStorage())
    for response in (
        client.put(OBJECT, params={"key": "a"}, content=b"x", headers=auth("alice")),
        client.get(OBJECT, params={"key": "a"}, headers=auth("alice")),
        client.delete(OBJECT, params={"key": "a"}, headers=auth("alice")),
        client.get(
            SIGNED,
            params={"key": "a", "method": "GET", "expires_seconds": 60},
            headers=auth("alice"),
        ),
    ):
        assert response.status_code == 503
        assert code_of(response.json()) == "storage_unavailable"
        assert "://" not in response.text


def test_signed_url_bounds_and_method() -> None:
    client = make_client()
    client.put(OBJECT, params={"key": "a"}, content=b"x", headers=auth("alice"))
    ok = client.get(
        SIGNED, params={"key": "a", "method": "GET", "expires_seconds": 900}, headers=auth("alice")
    )
    assert ok.status_code == 200 and "expires=900" in ok.json()["url"]
    for bad in (0, 901, -1):
        response = client.get(
            SIGNED,
            params={"key": "a", "method": "GET", "expires_seconds": bad},
            headers=auth("alice"),
        )
        assert response.status_code == 422 and code_of(response.json()) == "validation_error"


# ------------------------------------------------------------------ authorization


def test_tenant_b_cannot_reach_tenant_a_objects() -> None:
    client = make_client()
    data = b"secret of A"
    client.put(OBJECT, params={"key": "shared/name"}, content=data, headers=auth("alice"))
    for response in (
        client.get(OBJECT, params={"key": "shared/name"}, headers=auth("bob")),
        client.delete(OBJECT, params={"key": "shared/name"}, headers=auth("bob")),
        client.get(
            SIGNED,
            params={"key": "shared/name", "method": "GET", "expires_seconds": 60},
            headers=auth("bob"),
        ),
    ):
        assert response.status_code == 404 and code_of(response.json()) == "not_found"
    # A client-supplied tenant id cannot redirect the request either.
    spoof = client.get(
        OBJECT, params={"key": "shared/name", "tenant_id": str(TENANT_A)}, headers=auth("bob")
    )
    assert spoof.status_code == 422 and code_of(spoof.json()) == "client_tenant_id_rejected"
    # Tenant A's object is untouched.
    assert client.get(OBJECT, params={"key": "shared/name"}, headers=auth("alice")).content == data


def test_viewer_can_read_but_not_write_or_sign_put() -> None:
    client = make_client()
    client.put(OBJECT, params={"key": "a"}, content=b"x", headers=auth("alice"))
    assert client.get(OBJECT, params={"key": "a"}, headers=auth("viewer")).status_code == 200
    put = client.put(OBJECT, params={"key": "b"}, content=b"x", headers=auth("viewer"))
    assert put.status_code == 403 and code_of(put.json()) == "forbidden"
    delete = client.delete(OBJECT, params={"key": "a"}, headers=auth("viewer"))
    assert delete.status_code == 403
    sign = client.get(
        SIGNED, params={"key": "a", "method": "PUT", "expires_seconds": 60}, headers=auth("viewer")
    )
    assert sign.status_code == 403


def test_unauthenticated_and_uninstalled_app() -> None:
    client = make_client()
    assert client.get(OBJECT, params={"key": "a"}).status_code == 401
    other = client.get(
        "/api/v1/_test/storage/home/object", params={"key": "a"}, headers=auth("alice")
    )
    assert other.status_code == 404 and code_of(other.json()) == "not_found"


# ------------------------------------------------------------------ environment gating


@pytest.mark.parametrize("env", ["local", "test"])
def test_router_is_mounted_in_local_and_test(env: str) -> None:
    client = make_client(env)
    response = client.put(OBJECT, params={"key": "a"}, content=b"x", headers=auth("alice"))
    assert response.status_code == 201


@pytest.mark.parametrize("env", ["staging", "production"])
def test_router_is_absent_in_staging_and_production(env: str) -> None:
    client = make_client(env)
    unknown = client.get("/api/v1/does-not-exist", headers=auth("alice"))
    for response in (
        client.put(OBJECT, params={"key": "a"}, content=b"x", headers=auth("alice")),
        client.get(OBJECT, params={"key": "a"}, headers=auth("alice")),
        client.get(SIGNED, params={"key": "a", "method": "GET", "expires_seconds": 1}),
    ):
        assert response.status_code == 404
        assert code_of(response.json()) == "not_found"
        assert response.json()["error"]["message"] == unknown.json()["error"]["message"]
