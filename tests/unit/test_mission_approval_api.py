"""POST /approvals/{id}/decision: authz, status codes, expiry persistence, 503 when unwired.

No database. The decider is the real ``ApprovalService`` over the in-memory ``FakeTx`` of the
service tests, so role gate, self-approval by identity key, status and expiry rules are the real
ones. The commit-on-every-outcome contract is modelled by the fake keeping its state.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.domain.action_hash import ActionHashInput
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState, PolicyDecision
from mission_core.services.approval_ports import ApprovalDecisionOutcome
from mission_core.services.approval_service import (
    ApprovalActor,
    ApprovalRecord,
    ApprovalService,
    MissionRef,
)
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from test_mission_approval_service import FakeTx  # type: ignore[import-not-found]
from zogo_api.errors import ERROR_STATUS, ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT = uuid4()
OTHER_TENANT = uuid4()
NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
SETTINGS_ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}
BODY: dict[str, object] = {"decision": "approve", "rationale": "looks right"}


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    roles = {
        "owner": Role.OWNER,
        "admin": Role.ADMIN,
        "member": Role.MEMBER,
        "viewer": Role.VIEWER,
        "other-admin": Role.ADMIN,
    }

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        role = self.roles.get(subject)
        if role is None:
            return []
        tenant = OTHER_TENANT if subject == "other-admin" else TENANT
        return [Membership(tenant, "Alpha", role)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"]


class ServiceDecider:
    """Real service over a fake tx; mirrors SqlApprovalDecider without SQL."""

    def __init__(self, tx: FakeTx, now: datetime = NOW) -> None:
        self.tx = tx
        self.now = now
        self.calls: list[tuple[UUID, str, ApprovalActor]] = []

    def decide(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ApprovalActor,
        approval_id: UUID,
        decision: Literal["approve", "deny"],
        rationale: str,
    ) -> ApprovalDecisionOutcome:
        self.calls.append((tenant_id, app_id, actor))
        record = self.tx.approvals.get(approval_id)
        if record is not None and (record.tenant_id, record.app_id) != (tenant_id, app_id):
            self.tx.approvals.pop(approval_id)  # scoped lookup: invisible to this caller
            hidden = record
            try:
                result = ApprovalService().decide(
                    self.tx, actor, approval_id, decision, rationale, self.now
                )
            finally:
                self.tx.approvals[approval_id] = hidden
        else:
            result = ApprovalService().decide(
                self.tx, actor, approval_id, decision, rationale, self.now
            )
        return ApprovalDecisionOutcome(result, self.now)


def seed(
    tx: FakeTx, *, allow_self: bool = False, ttl: int = 600, requester: str = "member"
) -> ApprovalRecord:
    mission_id, task_id = uuid4(), uuid4()
    tx.states[mission_id] = MissionState.RUNNING
    ref = MissionRef(mission_id, TENANT, "cloud", IdentityKey("zogo-local", requester), "c")
    ah = ActionHashInput(
        str(TENANT), "cloud", str(mission_id), "cloud_issue_create", "1", "repo/x", "create",
        {"title": "t"}, f"{mission_id}:{task_id}:0",
    )  # fmt: skip
    decision = PolicyDecision(
        decision="require_approval",
        reason_code="approval_required",
        policy_version=1,
        approval_ttl_seconds=ttl,
        allow_self_approval=allow_self,
    )
    actor = ApprovalActor(ref.actor, "member", "user", "c")
    return ApprovalService().request(tx, ref, task_id, decision, ah, "Create issue", NOW, actor)


def make_client(decider: Any) -> TestClient:
    app = create_app(
        load_settings(SETTINGS_ENV), auth_adapter=FakeAuth(), directory=FakeDirectory()
    )
    app.state.approval_decider = decider
    return TestClient(app)


def post(client: TestClient, subject: str, approval_id: object, body: dict[str, object]) -> Any:
    return client.post(
        f"{API_PREFIX}/approvals/{approval_id}/decision",
        json=body,
        headers={"Authorization": f"Bearer {subject}", "X-Zogo-App": "cloud"},
    )


def code_of(response: Any) -> str:
    return ErrorEnvelope.model_validate(response.json()).error.code


def test_admin_approves_200_echoes_immutable_summary_and_audits() -> None:
    tx = FakeTx()
    record = seed(tx)
    decider = ServiceDecider(tx)
    response = post(make_client(decider), "admin", record.approval_id, BODY)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "approved" and data["approver_subject"] == "admin"
    assert data["action_summary"] == record.action_summary
    assert data["correlation_id"]
    assert tx.approvals[record.approval_id].status == "approved"
    assert tx.states[record.mission_id] is MissionState.RUNNING
    assert "approval_decided" in tx.audits
    _, app_id, actor = decider.calls[0]
    assert app_id == "cloud" and actor.role == "admin"
    assert (actor.identity.issuer, actor.identity.subject) == ("zogo-local", "admin")


def test_deny_returns_denied_and_fails_the_mission() -> None:
    tx = FakeTx()
    record = seed(tx)
    response = post(
        make_client(ServiceDecider(tx)),
        "owner",
        record.approval_id,
        {"decision": "deny", "rationale": "no"},
    )
    assert response.status_code == 200 and response.json()["status"] == "denied"
    assert tx.states[record.mission_id] is MissionState.FAILED


@pytest.mark.parametrize("subject", ["member", "viewer"])
def test_member_and_viewer_get_403_and_nothing_changes(subject: str) -> None:
    tx = FakeTx()
    record = seed(tx)
    decider = ServiceDecider(tx)
    response = post(make_client(decider), subject, record.approval_id, BODY)
    assert response.status_code == 403 and code_of(response) == "forbidden"
    assert decider.calls == []
    assert tx.approvals[record.approval_id].status == "pending"


def test_self_approval_is_refused_by_identity_key_unless_the_policy_allowed_it() -> None:
    tx = FakeTx()
    own = seed(tx, requester="admin")
    response = post(make_client(ServiceDecider(tx)), "admin", own.approval_id, BODY)
    assert response.status_code == 403 and code_of(response) == "self_approval_forbidden"
    assert tx.approvals[own.approval_id].status == "pending"

    allowed = seed(tx, requester="admin", allow_self=True)
    ok = post(make_client(ServiceDecider(tx)), "admin", allowed.approval_id, BODY)
    assert ok.status_code == 200


def test_approval_of_another_tenant_or_unknown_id_is_the_same_404() -> None:
    tx = FakeTx()
    record = seed(tx)
    client = make_client(ServiceDecider(tx))
    cross = post(client, "other-admin", record.approval_id, BODY)
    missing = post(client, "admin", uuid4(), BODY)
    assert cross.status_code == missing.status_code == 404
    assert code_of(cross) == code_of(missing) == "not_found"
    assert cross.json()["error"]["message"] == missing.json()["error"]["message"]
    assert tx.approvals[record.approval_id].status == "pending"


@pytest.mark.parametrize("first", ["approve", "deny"])
def test_second_decision_is_409_approval_not_pending(first: str) -> None:
    tx = FakeTx()
    record = seed(tx)
    client = make_client(ServiceDecider(tx))
    assert post(client, "admin", record.approval_id, {**BODY, "decision": first}).status_code == 200
    again = post(client, "owner", record.approval_id, BODY)
    assert again.status_code == 409 and code_of(again) == "approval_not_pending"


def test_decision_after_expiry_is_409_and_the_expiry_persists() -> None:
    tx = FakeTx()
    record = seed(tx, ttl=60)
    late = ServiceDecider(tx, now=NOW + timedelta(seconds=61))
    response = post(make_client(late), "admin", record.approval_id, BODY)
    assert response.status_code == 409 and code_of(response) == "approval_expired"
    assert tx.approvals[record.approval_id].status == "expired"
    assert tx.states[record.mission_id] is MissionState.FAILED
    assert "approval_expired" in tx.audits
    # the next call sees the persisted expiry as not pending
    assert code_of(post(make_client(late), "admin", record.approval_id, BODY)) == (
        "approval_not_pending"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"rationale": "x"},
        {"decision": "approved", "rationale": "x"},
        {"decision": "approve", "rationale": ""},
        {"decision": "approve", "rationale": "x" * 1001},
        {**BODY, "approver_subject": "someone"},
    ],
)
def test_invalid_body_is_422_and_does_not_reach_the_decider(body: dict[str, object]) -> None:
    tx = FakeTx()
    decider = ServiceDecider(tx)
    response = post(make_client(decider), "admin", seed(tx).approval_id, body)
    assert response.status_code == 422 and code_of(response) == "validation_error"
    assert decider.calls == []


def test_client_supplied_tenant_id_is_rejected() -> None:
    tx = FakeTx()
    decider = ServiceDecider(tx)
    response = post(
        make_client(decider), "admin", seed(tx).approval_id, {**BODY, "tenant_id": str(uuid4())}
    )
    assert response.status_code == 422 and code_of(response) == "client_tenant_id_rejected"
    assert decider.calls == []


def test_unwired_decider_is_503_feature_disabled_never_a_fake_approval() -> None:
    response = post(make_client(None), "admin", uuid4(), BODY)
    assert response.status_code == 503 and code_of(response) == "feature_disabled"
    assert "approved" not in response.text


def test_unauthenticated_is_401() -> None:
    client = make_client(None)
    response = client.post(f"{API_PREFIX}/approvals/{uuid4()}/decision", json=BODY)
    assert response.status_code == 401


def test_error_table_has_the_approval_codes() -> None:
    assert ERROR_STATUS["approval_not_pending"] == 409
    assert ERROR_STATUS["approval_expired"] == 409
    assert ERROR_STATUS["self_approval_forbidden"] == 403
