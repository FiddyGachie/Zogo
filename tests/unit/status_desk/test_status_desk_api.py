"""Status Desk components route: mounted, installation-gated and tenant-scoped (no database)."""

from __future__ import annotations

import base64
import os
from collections.abc import Sequence
from uuid import UUID

from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.seed import constants
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app, load_app_registry
from zogo_api.settings import load_settings

PATH = f"{API_PREFIX}/status-desk/components"
ALPHA, BETA = constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID
DB_URL = "postgresql://user:long-password-1@localhost:5432/zogo"


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _SeededDirectory:
    """Memberships and installations taken from the real seed constants."""

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        names = {t.id: t.name for t in constants.TENANTS}
        return [
            Membership(m.tenant_id, names[m.tenant_id], Role(m.role))
            for m in constants.MEMBERSHIPS
            if m.subject == subject
        ]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return [i.app_id for i in constants.INSTALLATIONS if i.tenant_id == tenant_id]


def _client() -> TestClient:
    registry, result = load_app_registry()
    assert result.ok
    old = os.environ.get("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY")
    os.environ["ZOGO_CLOUD_SECRET_FINGERPRINT_KEY"] = base64.b64encode(b"x" * 32).decode()
    try:
        app = create_app(
            load_settings(
                {"ZOGO_ENV": "test", "ZOGO_AUTH_MODE": "local_test", "ZOGO_DATABASE_URL": DB_URL}
            ),
            auth_adapter=_Auth(),
            directory=_SeededDirectory(),
            registry=registry,
            load_result=result,
        )
    finally:
        if old is None:
            os.environ.pop("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", None)
        else:
            os.environ["ZOGO_CLOUD_SECRET_FINGERPRINT_KEY"] = old
    return TestClient(app)


def _headers(subject: str, app: str = "status_desk", tenant: UUID | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {subject}", "X-Zogo-App": app}
    if tenant is not None:
        headers["X-Zogo-Tenant"] = str(tenant)
    return headers


def _code(response_json: object) -> str:
    return ErrorEnvelope.model_validate(response_json).error.code


def test_seed_installs_status_desk_for_alpha_only() -> None:
    installed = {(i.tenant_id, i.app_id) for i in constants.INSTALLATIONS}
    assert (ALPHA, "status_desk") in installed
    assert (BETA, "status_desk") not in installed


def test_seeded_member_loads_components() -> None:
    for subject in ("alice", "bob"):
        response = _client().get(PATH, headers=_headers(subject))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["app_id"] == "status_desk"
        assert [(c["name"], c["status"]) for c in body["components"]] == [
            ("API", "operational"),
            ("Worker", "operational"),
            ("Database", "operational"),
        ]


def test_tenant_without_installation_is_refused() -> None:
    response = _client().get(PATH, headers=_headers("carol"))
    assert response.status_code == 404
    assert _code(response.json()) == "not_found"


def test_cross_tenant_selection_is_refused() -> None:
    # dave belongs to both tenants; selecting beta (no installation) must not reach alpha data.
    response = _client().get(PATH, headers=_headers("dave", tenant=BETA))
    assert response.status_code == 404
    assert _code(response.json()) == "not_found"
    ok = _client().get(PATH, headers=_headers("dave", tenant=ALPHA))
    assert ok.status_code == 200


def test_other_installed_app_header_cannot_reach_the_route() -> None:
    response = _client().get(PATH, headers=_headers("alice", app="cloud"))
    assert response.status_code == 404


def test_missing_app_header_and_missing_auth_are_refused() -> None:
    client = _client()
    no_header = client.get(PATH, headers={"Authorization": "Bearer alice"})
    assert no_header.status_code == 400
    assert _code(no_header.json()) == "app_selection_required"
    assert client.get(PATH, headers={"X-Zogo-App": "status_desk"}).status_code == 401
