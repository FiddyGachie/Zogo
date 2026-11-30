"""POST /missions/{id}/reconcile: status codes, error codes and server-derived identity.

No database. The route gets a fake reconciler that returns or raises what the service would.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.domain.models import MissionState
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileErrorCode,
    ReconcileResult,
)
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT = uuid4()
MISSION = uuid4()
SETTINGS_ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    roles = {
        "owner": Role.OWNER,
        "admin": Role.ADMIN,
        "member": Role.MEMBER,
        "viewer": Role.VIEWER,
    }

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        role = self.roles.get(subject)
        return [] if role is None else [Membership(TENANT, "Alpha", role)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"] if tenant_id == TENANT else []


class FakeReconciler:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, str, ReconcileActor, UUID, ReconcileCommand]] = []
        self.raises: ReconcileErrorCode | None = None

    def reconcile(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult:
        self.calls.append((tenant_id, app_id, actor, mission_id, cmd))
        if self.raises is not None:
            raise ReconcileError(self.raises)
        return ReconcileResult(mission_id, MissionState.RUNNING, "none", ())


def make_client(reconciler: FakeReconciler | None) -> TestClient:
    app = create_app(
        load_settings(SETTINGS_ENV), auth_adapter=FakeAuth(), directory=FakeDirectory()
    )
    app.state.mission_reconciler = reconciler
    return TestClient(app)


def post(client: TestClient, subject: str, body: dict[str, object]) -> object:
    return client.post(
        f"{API_PREFIX}/missions/{MISSION}/reconcile",
        json=body,
        headers={"Authorization": f"Bearer {subject}", "X-Zogo-App": "cloud"},
    )


BODY: dict[str, object] = {
    "action": "resume",
    "rationale": "checked the service",
    "evidence_ids": [],
}


def test_admin_and_owner_get_200_with_the_new_state() -> None:
    reconciler = FakeReconciler()
    client = make_client(reconciler)
    for subject in ("admin", "owner"):
        response = post(client, subject, {**BODY, "evidence_ids": [str(uuid4())]})
        assert response.status_code == 200  # type: ignore[attr-defined]
        assert response.json() == {  # type: ignore[attr-defined]
            "mission_id": str(MISSION),
            "state": "running",
            "state_reason": "none",
        }
    tenant, app_id, actor, mission_id, cmd = reconciler.calls[0]
    assert (tenant, app_id, mission_id) == (TENANT, "cloud", MISSION)
    assert (actor.identity.issuer, actor.identity.subject) == ("zogo-local", "admin")
    assert cmd.action.value == "resume" and len(cmd.evidence_ids) == 1


@pytest.mark.parametrize("subject", ["member", "viewer"])
def test_member_and_viewer_get_403_forbidden_without_calling_the_service(subject: str) -> None:
    reconciler = FakeReconciler()
    response = post(make_client(reconciler), subject, BODY)
    assert response.status_code == 403  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == "forbidden"  # type: ignore[attr-defined]
    assert reconciler.calls == []


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("mission_not_in_needs_attention", 409),
        ("reconcile_action_not_applicable", 409),
        ("reconciliation_evidence_required", 422),
        ("forbidden", 403),
        ("not_found", 404),
        ("internal_error", 500),
    ],
)
def test_service_errors_map_to_the_documented_status_and_code(
    code: ReconcileErrorCode, status: int
) -> None:
    reconciler = FakeReconciler()
    reconciler.raises = code
    response = post(make_client(reconciler), "admin", BODY)
    assert response.status_code == status  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == code  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "body",
    [
        {"rationale": "x", "evidence_ids": []},
        {**BODY, "action": "explode"},
        {**BODY, "rationale": ""},
        {**BODY, "rationale": "x" * 1001},
        {**BODY, "evidence_ids": ["not-a-uuid"]},
    ],
)
def test_invalid_body_is_422_validation_error(body: dict[str, object]) -> None:
    reconciler = FakeReconciler()
    response = post(make_client(reconciler), "admin", body)
    assert response.status_code == 422  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == "validation_error"  # type: ignore[attr-defined]
    assert reconciler.calls == []


def test_missing_reconciler_is_503_feature_disabled_not_a_fake_success() -> None:
    response = post(make_client(None), "admin", BODY)
    assert response.status_code == 503  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == "feature_disabled"  # type: ignore[attr-defined]


def test_evidence_ids_default_to_empty_for_the_terminal_hook_resume() -> None:
    reconciler = FakeReconciler()
    response = post(
        make_client(reconciler), "admin", {"action": "resume", "rationale": "hook fixed"}
    )
    assert response.status_code == 200  # type: ignore[attr-defined]
    assert reconciler.calls[0][4].evidence_ids == ()


def test_client_supplied_tenant_id_is_rejected() -> None:
    reconciler = FakeReconciler()
    response = post(make_client(reconciler), "admin", {**BODY, "tenant_id": str(uuid4())})
    assert response.status_code == 422  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == "client_tenant_id_rejected"  # type: ignore[attr-defined]
    assert reconciler.calls == []
