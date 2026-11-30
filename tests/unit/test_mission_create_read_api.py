"""POST /missions and the GET mission, events and evidence routes (R2, R20).

No database. The routes get fake ports on ``app.state`` that return or raise what the services
would. The SQL itself is covered by the integration tests of the same names.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.domain.action_hash import request_hash
from mission_core.domain.models import MissionState
from mission_core.services.create_ports import (
    CreateActor,
    CreateCommand,
    CreateError,
    CreateErrorCode,
    CreateResult,
    StoredMission,
)
from mission_core.services.mission_catalog import (
    MissionTypeSpec,
    StaticMissionCatalog,
    inputs_violations,
)
from mission_core.services.mission_read_ports import (
    EventView,
    EvidenceView,
    MissionDetail,
)
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ERROR_STATUS
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT_A = UUID("00000000-0000-0000-0000-00000000000a")
TENANT_B = UUID("00000000-0000-0000-0000-00000000000b")
NOW = datetime(2025, 1, 1, tzinfo=UTC)
CANARY = "CANARY-SECRET-VALUE-9f3"
KEY = "idem-key-0001"
BASE_ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "target": {"type": "string", "maxLength": 20},
        "nested": {"type": "object", "properties": {"n": {"type": "integer"}}},
    },
    "required": ["target"],
    "additionalProperties": False,
}


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    roles = {
        "owner": (TENANT_A, Role.OWNER),
        "admin": (TENANT_A, Role.ADMIN),
        "member": (TENANT_A, Role.MEMBER),
        "viewer": (TENANT_A, Role.VIEWER),
        "other": (TENANT_B, Role.OWNER),
    }

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        found = self.roles.get(subject)
        return [] if found is None else [Membership(found[0], "T", found[1])]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return {TENANT_A: ["cloud", "home"], TENANT_B: ["cloud"]}.get(tenant_id, [])


class FakeCreator:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, str, CreateActor, CreateCommand]] = []
        self.raises: CreateErrorCode | None = None
        self._by_key: dict[tuple[UUID, str, str], StoredMission] = {}

    def create(
        self, tenant_id: UUID, app_id: str, actor: CreateActor, cmd: CreateCommand
    ) -> CreateResult:
        self.calls.append((tenant_id, app_id, actor, cmd))
        if self.raises is not None:
            raise CreateError(self.raises)
        existing = self._by_key.get((tenant_id, app_id, cmd.idempotency_key))
        if existing is not None:
            return CreateResult(existing, True)
        stored = StoredMission(
            cmd.mission_id,
            cmd.mission_type,
            app_id,
            MissionState.QUEUED,
            1,
            cmd.request_hash,
            actor.correlation_id,
            NOW,
            NOW,
        )
        self._by_key[(tenant_id, app_id, cmd.idempotency_key)] = stored
        return CreateResult(stored, False)


def _detail(app_id: str, mission_id: UUID) -> MissionDetail:
    return MissionDetail(
        mission_id,
        "scan",
        app_id,
        "look at it",
        "queued",
        "none",
        False,
        "corr-0001",
        NOW,
        NOW,
        NOW,
    )


class FakeReader:
    def __init__(self) -> None:
        self.missions: dict[tuple[UUID, str, UUID], MissionDetail] = {}
        self.event_calls: list[tuple[int, int]] = []
        self.evidence_calls: list[tuple[str | None, int]] = []

    def get_mission(self, tenant_id: UUID, app_id: str, mission_id: UUID) -> MissionDetail | None:
        return self.missions.get((tenant_id, app_id, mission_id))

    def list_events(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, after_sequence: int, limit: int
    ) -> list[EventView] | None:
        if (tenant_id, app_id, mission_id) not in self.missions:
            return None
        self.event_calls.append((after_sequence, limit))
        return [
            EventView(uuid4(), seq, "mission_created", "corr-0001", "user", {"k": "v"}, NOW)
            for seq in range(1, 6)
            if seq > after_sequence
        ][:limit]

    def list_evidence(
        self, tenant_id: UUID, app_id: str, mission_id: UUID, label: str | None, limit: int
    ) -> list[EvidenceView] | None:
        if (tenant_id, app_id, mission_id) not in self.missions:
            return None
        self.evidence_calls.append((label, limit))
        labels = ["observed", "reported", "observed"]
        return [
            EvidenceView(
                uuid4(), name, "src", None, None, None, NOW, None, None, "0.90", None, {}, None
            )
            for name in labels
            if label is None or name == label
        ][:limit]


class Rig:
    def __init__(self, env: dict[str, str] | None = None) -> None:
        self.creator = FakeCreator()
        self.reader = FakeReader()
        app = create_app(
            load_settings({**BASE_ENV, **(env or {})}),
            auth_adapter=FakeAuth(),
            directory=FakeDirectory(),
        )
        app.state.mission_creator = self.creator
        app.state.mission_reader = self.reader
        app.state.mission_catalog = StaticMissionCatalog(
            [
                MissionTypeSpec("cloud", "scan", SCHEMA),
                MissionTypeSpec("cloud", "needs_cap", {"type": "object"}, ("cap.write",)),
            ]
        )
        app.state.registry = SimpleNamespace(
            get=lambda app_id: SimpleNamespace(required_permissions=("cap.read",))
        )
        self.app = app
        self.client = TestClient(app)

    def post(
        self,
        body: dict[str, Any] | None = None,
        *,
        subject: str = "member",
        app: str | None = "cloud",
        key: str | None = KEY,
        extra: dict[str, str] | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {subject}"}
        if app is not None:
            headers["X-Zogo-App"] = app
        if key is not None:
            headers["Idempotency-Key"] = key
        headers.update(extra or {})
        payload = (
            {"mission_type": "scan", "objective": "check", "inputs": {"target": "x"}}
            if body is None
            else body
        )
        return self.client.post(f"{API_PREFIX}/missions", json=payload, headers=headers)

    def get(self, path: str, *, subject: str = "member", app: str | None = "cloud") -> Any:
        headers = {"Authorization": f"Bearer {subject}"}
        if app is not None:
            headers["X-Zogo-App"] = app
        return self.client.get(f"{API_PREFIX}{path}", headers=headers)


def _code(response: Any) -> str:
    return str(response.json()["error"]["code"])


# ------------------------------------------------------------------------------------ create


def test_create_returns_201_with_the_design_body_and_server_derived_inputs() -> None:
    rig = Rig()
    response = rig.post(extra={"X-Correlation-ID": "corr-abcdef01"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {
        "mission_id",
        "state",
        "mission_type",
        "app_id",
        "correlation_id",
        "created_at",
        "deadline_at",
    }
    assert (body["state"], body["mission_type"], body["app_id"]) == ("queued", "scan", "cloud")
    assert body["correlation_id"] == "corr-abcdef01"
    assert "Idempotent-Replay" not in response.headers
    tenant, app_id, actor, cmd = rig.creator.calls[0]
    assert (tenant, app_id) == (TENANT_A, "cloud")
    assert (actor.identity.issuer, actor.identity.subject) == ("zogo-local", "member")
    assert cmd.idempotency_key == KEY and cmd.app_id == "cloud"


def test_create_passes_the_configured_limits_and_the_canonical_request_hash() -> None:
    rig = Rig({"ZOGO_MAX_ACTIVE_MISSIONS_PER_TENANT": "3", "ZOGO_MISSION_DEADLINE_SECONDS": "120"})
    rig.post({"inputs": {"target": "x"}, "objective": "check", "mission_type": "scan"})
    cmd = rig.creator.calls[0][3]
    assert (cmd.max_active_missions, cmd.deadline_seconds) == (3, 120)
    reordered = request_hash(
        {"inputs": {"target": "x"}, "mission_type": "scan", "objective": "check"}
    )
    assert cmd.request_hash == reordered


def test_default_limits_come_from_settings() -> None:
    rig = Rig()
    rig.post()
    cmd = rig.creator.calls[0][3]
    assert (cmd.max_active_missions, cmd.deadline_seconds) == (20, 3600)


def test_replay_returns_200_with_the_replay_header() -> None:
    rig = Rig()
    first = rig.post()
    second = rig.post()
    assert (first.status_code, second.status_code) == (201, 200)
    assert second.headers["Idempotent-Replay"] == "true"
    assert second.json()["mission_id"] == first.json()["mission_id"]


@pytest.mark.parametrize("key", [None, "short", "has space key", "x" * 129, "bad/key-0001"])
def test_bad_or_missing_idempotency_key_is_422_validation_error(key: str | None) -> None:
    rig = Rig()
    response = rig.post(key=key)
    assert response.status_code == 422
    assert _code(response) == "validation_error"
    assert rig.creator.calls == []


def test_unknown_mission_type_is_422() -> None:
    rig = Rig()
    response = rig.post({"mission_type": "nope", "objective": "x", "inputs": {}})
    assert (response.status_code, _code(response)) == (422, "unknown_mission_type")
    assert rig.creator.calls == []


def test_mission_type_of_another_app_is_unknown() -> None:
    rig = Rig()
    response = rig.post(app="home")
    assert (response.status_code, _code(response)) == (422, "unknown_mission_type")


def test_missing_capability_is_403_capability_not_permitted() -> None:
    rig = Rig()
    response = rig.post({"mission_type": "needs_cap", "objective": "x", "inputs": {}})
    assert (response.status_code, _code(response)) == (403, "capability_not_permitted")
    assert rig.creator.calls == []


def test_capability_check_fails_closed_without_a_manifest() -> None:
    rig = Rig()
    rig.app.state.registry = SimpleNamespace(get=lambda app_id: None)
    response = rig.post({"mission_type": "needs_cap", "objective": "x", "inputs": {}})
    assert (response.status_code, _code(response)) == (403, "capability_not_permitted")


def test_granted_capability_creates() -> None:
    rig = Rig()
    rig.app.state.registry = SimpleNamespace(
        get=lambda app_id: SimpleNamespace(required_permissions=("cap.write",))
    )
    response = rig.post({"mission_type": "needs_cap", "objective": "x", "inputs": {}})
    assert response.status_code == 201


def test_invalid_inputs_are_422_with_details_that_never_echo_values() -> None:
    rig = Rig()
    body = {
        "mission_type": "scan",
        "objective": "x",
        "inputs": {"target": 5, CANARY: CANARY, "nested": {"n": CANARY}},
    }
    response = rig.post(body)
    assert (response.status_code, _code(response)) == (422, "validation_error")
    assert CANARY not in response.text
    details = response.json()["error"]["details"]
    assert details
    assert {"loc": ["body", "inputs", "target"], "msg": "Does not satisfy 'type'"} in details
    assert {"loc": ["body", "inputs", "nested", "n"], "msg": "Does not satisfy 'type'"} in details
    assert rig.creator.calls == []


def test_missing_required_input_is_422() -> None:
    rig = Rig()
    response = rig.post({"mission_type": "scan", "objective": "x", "inputs": {}})
    assert (response.status_code, _code(response)) == (422, "validation_error")


def test_float_in_inputs_is_422_validation_error() -> None:
    rig = Rig()
    rig.app.state.mission_catalog = StaticMissionCatalog([MissionTypeSpec("cloud", "scan")])
    response = rig.post({"mission_type": "scan", "objective": "x", "inputs": {"ratio": 0.5}})
    assert (response.status_code, _code(response)) == (422, "validation_error")
    assert rig.creator.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"mission_type": "scan", "objective": "", "inputs": {"target": "x"}},
        {"mission_type": "scan", "objective": "x" * 2001, "inputs": {"target": "x"}},
        {"mission_type": "scan", "objective": "x", "inputs": {"target": "x"}, "extra": 1},
        {"objective": "x"},
    ],
)
def test_invalid_body_is_422_validation_error(body: dict[str, Any]) -> None:
    rig = Rig()
    response = rig.post(body)
    assert (response.status_code, _code(response)) == (422, "validation_error")


@pytest.mark.parametrize(("subject", "status"), [("viewer", 403), ("member", 201), ("admin", 201)])
def test_role_matrix_for_create(subject: str, status: int) -> None:
    rig = Rig()
    response = rig.post(subject=subject)
    assert response.status_code == status
    if status == 403:
        assert _code(response) == "forbidden"
        assert rig.creator.calls == []


def test_owner_may_create() -> None:
    assert Rig().post(subject="owner").status_code == 201


def test_create_without_authorization_is_401() -> None:
    rig = Rig()
    response = rig.client.post(
        f"{API_PREFIX}/missions",
        json={"mission_type": "scan", "objective": "x", "inputs": {}},
        headers={"X-Zogo-App": "cloud", "Idempotency-Key": KEY},
    )
    assert (response.status_code, _code(response)) == (401, "unauthenticated")


def test_missing_app_header_is_400_app_selection_required() -> None:
    rig = Rig()
    response = rig.post(app=None)
    assert (response.status_code, _code(response)) == (400, "app_selection_required")
    assert rig.creator.calls == []


def test_app_not_installed_for_the_tenant_is_404() -> None:
    rig = Rig()
    response = rig.post(subject="other", app="home")
    assert (response.status_code, _code(response)) == (404, "not_found")
    assert rig.creator.calls == []


def test_client_app_id_in_body_is_422_and_creates_nothing() -> None:
    rig = Rig()
    response = rig.post({"mission_type": "scan", "objective": "x", "inputs": {}, "app_id": "home"})
    assert (response.status_code, _code(response)) == (422, "client_app_id_rejected")
    assert rig.creator.calls == []


def test_foreign_tenant_id_in_body_is_422() -> None:
    rig = Rig()
    response = rig.post(
        {
            "mission_type": "scan",
            "objective": "x",
            "inputs": {"target": "x"},
            "tenant_id": str(TENANT_B),
        }
    )
    assert (response.status_code, _code(response)) == (422, "client_tenant_id_rejected")
    assert rig.creator.calls == []


def test_equal_tenant_id_in_body_is_ignored() -> None:
    rig = Rig()
    response = rig.post(
        {
            "mission_type": "scan",
            "objective": "x",
            "inputs": {"target": "x"},
            "tenant_id": str(TENANT_A),
        }
    )
    assert response.status_code == 201
    assert rig.creator.calls[0][0] == TENANT_A


def test_tenant_id_and_app_id_in_query_are_rejected() -> None:
    rig = Rig()
    headers = {"Authorization": "Bearer member", "X-Zogo-App": "cloud", "Idempotency-Key": KEY}
    body = {"mission_type": "scan", "objective": "x", "inputs": {"target": "x"}}
    other_tenant = rig.client.post(
        f"{API_PREFIX}/missions?tenant_id={TENANT_B}", json=body, headers=headers
    )
    app_id = rig.client.post(f"{API_PREFIX}/missions?app_id=home", json=body, headers=headers)
    assert _code(other_tenant) == "client_tenant_id_rejected"
    assert _code(app_id) == "client_app_id_rejected"
    assert rig.creator.calls == []


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("validation_error", 422),
        ("forbidden", 403),
        ("invalid_mission_type", 422),
        ("idempotency_key_conflict", 409),
        ("mission_quota_exceeded", 429),
    ],
)
def test_create_errors_map_to_the_error_table(code: CreateErrorCode, status: int) -> None:
    rig = Rig()
    rig.creator.raises = code
    response = rig.post()
    assert (response.status_code, _code(response)) == (status, code)
    assert response.json()["error"]["correlation_id"]


def test_mission_type_with_a_disabled_tool_is_503_feature_disabled() -> None:
    rig = Rig()
    rig.app.state.policy_startup = SimpleNamespace(is_mission_type_available=lambda t: False)
    response = rig.post()
    assert (response.status_code, _code(response)) == (503, "feature_disabled")
    assert rig.creator.calls == []


@pytest.mark.parametrize("missing", ["mission_creator", "mission_catalog"])
def test_create_is_503_feature_disabled_when_unwired(missing: str) -> None:
    rig = Rig()
    setattr(rig.app.state, missing, None)
    response = rig.post()
    assert (response.status_code, _code(response)) == (503, "feature_disabled")


def test_unwired_create_still_checks_authentication_and_role_first() -> None:
    rig = Rig()
    rig.app.state.mission_creator = None
    assert rig.post(subject="viewer").status_code == 403


# ------------------------------------------------------------------------------------- reads


def _seed(rig: Rig, tenant: UUID = TENANT_A, app: str = "cloud") -> UUID:
    mission_id = uuid4()
    rig.reader.missions[(tenant, app, mission_id)] = _detail(app, mission_id)
    return mission_id


def test_get_mission_returns_the_design_body_for_every_role() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    for subject in ("viewer", "member", "admin", "owner"):
        response = rig.get(f"/missions/{mission_id}", subject=subject)
        assert response.status_code == 200, response.text
    body = response.json()
    assert body["mission_id"] == str(mission_id)
    assert set(body) == {
        "mission_id",
        "mission_type",
        "app_id",
        "objective",
        "state",
        "state_reason",
        "cancel_requested",
        "correlation_id",
        "created_at",
        "updated_at",
        "deadline_at",
        "tasks",
        "pending_approvals",
    }


def test_not_found_is_identical_for_missing_other_tenant_and_other_app() -> None:
    rig = Rig()
    mine = _seed(rig)
    other_tenant = _seed(rig, TENANT_B, "cloud")
    other_app = _seed(rig, TENANT_A, "home")
    responses = [
        rig.get(f"/missions/{uuid4()}"),  # does not exist
        rig.get(f"/missions/{other_tenant}"),  # another tenant
        rig.get(f"/missions/{other_app}"),  # another app of the same tenant
    ]
    assert all(r.status_code == 404 for r in responses)
    bodies = [r.json()["error"] for r in responses]
    assert {(b["code"], b["message"], tuple(b["details"])) for b in bodies} == {
        ("not_found", "Not found", ())
    }
    assert rig.get(f"/missions/{mine}").status_code == 200
    for suffix in ("/events", "/evidence"):
        foreign = [
            rig.get(f"/missions/{other_tenant}{suffix}"),
            rig.get(f"/missions/{other_app}{suffix}"),
            rig.get(f"/missions/{uuid4()}{suffix}"),
        ]
        assert {(r.status_code, _code(r)) for r in foreign} == {(404, "not_found")}


def test_reads_require_authentication_and_the_app_header() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    unauthenticated = rig.client.get(
        f"{API_PREFIX}/missions/{mission_id}", headers={"X-Zogo-App": "cloud"}
    )
    assert unauthenticated.status_code == 401
    no_app = rig.get(f"/missions/{mission_id}", app=None)
    assert (no_app.status_code, _code(no_app)) == (400, "app_selection_required")
    uninstalled = rig.get(f"/missions/{mission_id}", subject="other", app="home")
    assert (uninstalled.status_code, _code(uninstalled)) == (404, "not_found")


def test_malformed_mission_id_is_422() -> None:
    assert _code(Rig().get("/missions/not-a-uuid")) == "validation_error"


def test_events_default_and_explicit_pagination() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    default = rig.get(f"/missions/{mission_id}/events")
    assert default.status_code == 200
    assert (default.json()["after_sequence"], default.json()["limit"]) == (0, 50)
    assert [e["sequence"] for e in default.json()["events"]] == [1, 2, 3, 4, 5]
    paged = rig.get(f"/missions/{mission_id}/events?after_sequence=2&limit=2")
    assert [e["sequence"] for e in paged.json()["events"]] == [3, 4]
    assert rig.reader.event_calls == [(0, 50), (2, 2)]


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=201", "limit=-1", "after_sequence=-1", "limit=x", "after_sequence=x"],
)
def test_events_query_limits_are_422(query: str) -> None:
    rig = Rig()
    mission_id = _seed(rig)
    response = rig.get(f"/missions/{mission_id}/events?{query}")
    assert (response.status_code, _code(response)) == (422, "validation_error")
    assert rig.reader.event_calls == []


def test_events_limit_bounds_are_accepted() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    assert rig.get(f"/missions/{mission_id}/events?limit=1").status_code == 200
    assert rig.get(f"/missions/{mission_id}/events?limit=200").status_code == 200


def test_evidence_label_filter() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    everything = rig.get(f"/missions/{mission_id}/evidence")
    observed = rig.get(f"/missions/{mission_id}/evidence?label=observed")
    assert [e["label"] for e in everything.json()["evidence"]] == [
        "observed",
        "reported",
        "observed",
    ]
    assert [e["label"] for e in observed.json()["evidence"]] == ["observed", "observed"]
    assert observed.json()["label"] == "observed"
    assert rig.reader.evidence_calls == [(None, 50), ("observed", 50)]


@pytest.mark.parametrize("query", ["label=bogus", "label=", "limit=0", "limit=201"])
def test_evidence_query_validation_is_422(query: str) -> None:
    rig = Rig()
    mission_id = _seed(rig)
    response = rig.get(f"/missions/{mission_id}/evidence?{query}")
    assert (response.status_code, _code(response)) == (422, "validation_error")


@pytest.mark.parametrize("label", ["observed", "reported", "inferred", "assumed", "disputed"])
def test_every_evidence_label_is_accepted(label: str) -> None:
    rig = Rig()
    mission_id = _seed(rig)
    assert rig.get(f"/missions/{mission_id}/evidence?label={label}").status_code == 200


def test_client_tenant_id_in_a_read_query_is_rejected() -> None:
    rig = Rig()
    mission_id = _seed(rig)
    response = rig.get(f"/missions/{mission_id}/events?tenant_id={TENANT_B}")
    assert (response.status_code, _code(response)) == (422, "client_tenant_id_rejected")


@pytest.mark.parametrize("suffix", ["", "/events", "/evidence"])
def test_reads_are_503_feature_disabled_when_unwired(suffix: str) -> None:
    rig = Rig()
    mission_id = _seed(rig)
    rig.app.state.mission_reader = None
    response = rig.get(f"/missions/{mission_id}{suffix}")
    assert (response.status_code, _code(response)) == (503, "feature_disabled")


# ----------------------------------------------------------------------------- unit helpers


def test_error_table_has_the_mission_create_codes() -> None:
    assert ERROR_STATUS["app_selection_required"] == 400
    assert ERROR_STATUS["unknown_mission_type"] == 422
    assert ERROR_STATUS["capability_not_permitted"] == 403
    assert ERROR_STATUS["invalid_mission_type"] == 422


def test_inputs_violations_hide_client_chosen_keys_and_cap_the_list() -> None:
    schema = {
        "type": "object",
        "properties": {"a": {"type": "integer"}},
        "additionalProperties": False,
    }
    details = inputs_violations(schema, {"a": "x", CANARY: 1})
    assert CANARY not in str(details)
    assert details == [
        {"loc": ["body", "inputs"], "msg": "Does not satisfy 'additionalProperties'"},
        {"loc": ["body", "inputs", "a"], "msg": "Does not satisfy 'type'"},
    ]
    many = {"type": "array", "items": {"type": "integer"}}
    assert len(inputs_violations(many, ["x"] * 80)) == 50


def test_static_catalog_rejects_a_malformed_schema_at_startup() -> None:
    from jsonschema.exceptions import SchemaError  # type: ignore[import-untyped]

    with pytest.raises(SchemaError):
        StaticMissionCatalog([MissionTypeSpec("cloud", "bad", {"type": "nonsense"})])
