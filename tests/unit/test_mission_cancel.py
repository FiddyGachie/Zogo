"""Cancellation (R15): pure decision, ``MissionService.cancel`` with a fake tx, and the route.

No database. The SQL transaction is covered by the integration test of the same name.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import IntentStatus, MissionState
from mission_core.services.action_executor import IntentRecord
from mission_core.services.cancel_ports import (
    CancelActor,
    CancelCommand,
    CancelError,
    CancelErrorCode,
    CancelMission,
    CancelResult,
    CancelTx,
)
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_cancel import EvidenceFact, cancel_decision
from mission_core.services.reconcile_ports import ReconcileActor, ReconcileMission
from mission_core.services.terminal_hooks import (
    TerminalContext,
    VerificationSummary,
    register_terminal_hook,
)
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT = uuid4()
OWNER_OF_MISSION = IdentityKey("iss", "ada")
OTHER = IdentityKey("iss", "bob")
OTHER_ISSUER = IdentityKey("other-iss", "ada")  # same subject, different issuer

ALL_STATES = [s.value for s in MissionState]
TERMINAL = ["succeeded", "failed", "cancelled"]
M13_STATES = ["queued", "planning", "running", "awaiting_approval", "verifying"]


# --------------------------------------------------------------------------- pure decision


@pytest.mark.parametrize("state", ALL_STATES)
@pytest.mark.parametrize("requested", [False, True])
@pytest.mark.parametrize("open_intent", [False, True])
@pytest.mark.parametrize("role", ["owner", "admin", "member", "viewer", None])
@pytest.mark.parametrize("mine", [False, True])
def test_cancel_decision_table(
    state: str, requested: bool, open_intent: bool, role: str | None, mine: bool
) -> None:
    requester = OWNER_OF_MISSION if mine else OTHER
    got = cancel_decision(role, requester, OWNER_OF_MISSION, state, requested, open_intent)
    allowed = role in {"owner", "admin"} or (role == "member" and mine)
    if not allowed:
        expected = "forbidden"
    elif state in TERMINAL:
        expected = "mission_terminal"
    elif state == "needs_attention":
        expected = "reconciliation_required"
    elif requested or open_intent:
        expected = "accepted"
    else:
        expected = "cancelled"
    assert got == expected


def test_own_mission_rule_compares_issuer_and_subject() -> None:
    assert (
        cancel_decision("member", OTHER_ISSUER, OWNER_OF_MISSION, "running", False, False)
        == "forbidden"
    )
    assert (
        cancel_decision("member", OWNER_OF_MISSION, OWNER_OF_MISSION, "running", False, False)
        == "cancelled"
    )


# --------------------------------------------------------------------------- service with a fake tx


@dataclass
class World:
    mission: CancelMission
    role: str | None = "member"
    intents: dict[UUID, IntentRecord] = field(default_factory=dict)
    tasks: dict[UUID, str] = field(default_factory=dict)
    approvals_withdrawn: int = 0
    hook_failures: int = 0
    events: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    audits: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    cancel_marks: int = 0
    opened: int = 0


class FakeTx:
    def __init__(self, world: World) -> None:
        self.w = world

    def load_cancel_mission(self, mission_id: UUID) -> CancelMission | None:
        return self.w.mission if mission_id == self.w.mission.mission_id else None

    def load_mission(self, mission_id: UUID) -> ReconcileMission | None:
        return self.load_cancel_mission(mission_id)

    def mark_cancel_requested(self, mission_id: UUID) -> None:
        self.w.cancel_marks += 1
        self.w.mission = replace(self.w.mission, cancel_requested=True)

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.w.role

    def open_intents(self, mission_id: UUID) -> list[IntentRecord]:
        return [i for i in self.w.intents.values() if i.status in {"intended", "unresolved"}]

    def evidence(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> list[EvidenceFact]:
        return []

    def finish_intent(self, intent_id: UUID, status: IntentStatus) -> bool:
        raise AssertionError("cancel never finishes an intent")

    def set_task_status(self, task_id: UUID, status: str) -> None:
        raise AssertionError("cancel changes tasks only through cancel_open_tasks")

    def set_task_retry(self, task_id: UUID, retry: int) -> None:
        raise AssertionError("cancel never retries a task")

    def cancel_open_tasks(self, mission_id: UUID) -> int:
        n = 0
        for task_id, status in self.w.tasks.items():
            if status in {"pending", "awaiting_approval", "needs_attention"}:
                self.w.tasks[task_id] = "cancelled"
                n += 1
        return n

    def withdraw_pending_approvals(self, mission_id: UUID) -> int:
        self.w.approvals_withdrawn += 1
        return 1

    def reset_terminal_hook_failures(self, mission_id: UUID) -> None:
        raise AssertionError("cancel never resets the hook counter")

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        assert self.w.mission.state is expected
        self.w.mission = replace(self.w.mission, state=new, state_reason=reason)

    def stored_state(self, mission_id: UUID) -> MissionState:
        return self.w.mission.state

    def verification_summary(self, mission_id: UUID) -> VerificationSummary:
        return VerificationSummary(0, 0, 0)

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: ReconcileActor
    ) -> None:
        self.w.events.append((event_type, payload))

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None:
        self.w.audits.append((action, payload))

    def record_terminal_hook_failure(
        self, mission_id: UUID, hook_name: str, actor: ReconcileActor
    ) -> None:
        self.w.hook_failures += 1
        self.w.events.append(("terminal_hook_failed", {"hook": hook_name}))


def _opener(world: World):  # type: ignore[no-untyped-def]
    @contextmanager
    def open_tx() -> Iterator[CancelTx]:
        snapshot = copy.deepcopy(world.__dict__)
        world.opened += 1
        try:
            yield FakeTx(world)
        except BaseException:
            opened = world.opened
            world.__dict__.update(snapshot)  # rollback
            world.opened = opened
            raise

    return open_tx


def _world(
    state: MissionState = MissionState.RUNNING,
    *,
    role: str | None = "member",
    in_flight: bool = False,
    requested: bool = False,
) -> tuple[World, UUID]:
    mission_id, task_id = uuid4(), uuid4()
    mission = CancelMission(
        mission_id,
        TENANT,
        f"app-{uuid4().hex[:8]}",
        "reference_noop",
        state,
        "none",
        1,
        OWNER_OF_MISSION.issuer,
        OWNER_OF_MISSION.subject,
        requested,
    )
    world = World(mission, role)
    world.tasks[task_id] = "pending"
    if in_flight:
        world.intents[uuid4()] = IntentRecord(
            uuid4(), mission_id, task_id, "k", "a" * 64, "t", "restart", "intended", None, {}
        )
    return world, task_id


def _cancel(
    world: World,
    who: IdentityKey = OWNER_OF_MISSION,
    reason: str | None = "no longer needed",
    mission_id: UUID | None = None,
) -> CancelResult:
    return MissionService().cancel(
        _opener(world),
        CancelActor(who, "corr-c"),
        mission_id or world.mission.mission_id,
        CancelCommand(reason),
    )


@pytest.mark.parametrize("state", [MissionState(s) for s in M13_STATES])
def test_no_open_intent_gives_200_cancelled_with_m13(state: MissionState) -> None:
    world, task_id = _world(state)
    result = _cancel(world)
    assert (result.state, result.completed, result.cancel_requested) == (
        MissionState.CANCELLED,
        True,
        True,
    )
    assert world.mission.state is MissionState.CANCELLED
    assert world.mission.state_reason == "cancelled_by_user"
    assert world.cancel_marks == 1
    assert world.tasks[task_id] == "cancelled"  # R15.6
    assert world.approvals_withdrawn == 1
    types = [t for t, _ in world.events]
    assert types == ["cancel_requested", "state_transition"]
    assert world.events[1][1]["transition"] == "M13"
    assert [a for a, _ in world.audits] == ["cancel_requested"]
    assert world.audits[0][1]["requested_by_subject"] == "ada"


def test_in_flight_intent_gives_202_and_leaves_state_tasks_and_approvals_alone() -> None:
    world, task_id = _world(in_flight=True)
    result = _cancel(world)
    assert (result.state, result.completed, result.cancel_requested) == (
        MissionState.RUNNING,
        False,
        True,
    )
    assert world.mission.state is MissionState.RUNNING
    assert world.mission.cancel_requested  # the worker now starts nothing new
    assert world.cancel_marks == 1
    assert world.tasks[task_id] == "pending"
    assert world.approvals_withdrawn == 0
    assert [t for t, _ in world.events] == ["cancel_requested"]
    assert world.events[0][1]["in_flight"] is True


def test_repeated_request_is_202_and_changes_nothing() -> None:
    world, _ = _world(in_flight=True, requested=True)
    result = _cancel(world)
    assert (result.completed, result.cancel_requested, result.state) == (
        False,
        True,
        MissionState.RUNNING,
    )
    assert world.cancel_marks == 0
    assert world.events == [] and world.audits == []


@pytest.mark.parametrize("state", [MissionState(s) for s in TERMINAL])
def test_terminal_mission_is_409_mission_terminal(state: MissionState) -> None:
    world, _ = _world(state)
    with pytest.raises(CancelError) as err:
        _cancel(world)
    assert err.value.code == "mission_terminal"
    assert world.events == [] and world.cancel_marks == 0


def test_needs_attention_is_409_reconciliation_required() -> None:
    world, _ = _world(MissionState.NEEDS_ATTENTION, in_flight=True)
    with pytest.raises(CancelError) as err:
        _cancel(world)
    assert err.value.code == "reconciliation_required"
    assert world.mission.state is MissionState.NEEDS_ATTENTION and world.cancel_marks == 0


@pytest.mark.parametrize("role", ["viewer", None])
def test_viewer_and_non_member_are_403(role: str | None) -> None:
    world, _ = _world(role=role)
    with pytest.raises(CancelError) as err:
        _cancel(world)
    assert err.value.code == "forbidden"
    assert world.mission.state is MissionState.RUNNING and world.events == []


def test_member_may_cancel_only_their_own_mission_by_issuer_and_subject() -> None:
    world, _ = _world()
    for stranger in (OTHER, OTHER_ISSUER):
        with pytest.raises(CancelError) as err:
            _cancel(world, who=stranger)
        assert err.value.code == "forbidden"
    assert world.cancel_marks == 0
    assert _cancel(world, who=OWNER_OF_MISSION).completed


@pytest.mark.parametrize("role", ["admin", "owner"])
def test_admin_and_owner_may_cancel_any_mission(role: str) -> None:
    world, _ = _world(role=role)
    assert _cancel(world, who=OTHER).state is MissionState.CANCELLED


def test_unknown_mission_is_404() -> None:
    world, _ = _world()
    with pytest.raises(CancelError) as err:
        _cancel(world, mission_id=uuid4())
    assert err.value.code == "not_found"


def test_reason_longer_than_500_is_validation_error_and_none_is_allowed() -> None:
    world, _ = _world()
    with pytest.raises(CancelError) as err:
        _cancel(world, reason="x" * 501)
    assert err.value.code == "validation_error"
    assert world.opened == 0
    assert _cancel(world, reason=None).completed
    world2, _ = _world()
    assert _cancel(world2, reason="x" * 500).completed


def test_terminal_hook_runs_for_m13_and_failure_rolls_back_and_counts() -> None:
    world, task_id = _world()
    seen: list[MissionState] = []

    def hook(context: TerminalContext, verification: VerificationSummary) -> None:
        seen.append(context.state)

    register_terminal_hook(world.mission.app_id, "reference_noop", hook)
    _cancel(world)
    assert seen == [MissionState.CANCELLED]

    broken_world, broken_task = _world()

    def broken(context: TerminalContext, verification: VerificationSummary) -> None:
        raise RuntimeError("secret detail must not leak")

    register_terminal_hook(broken_world.mission.app_id, "reference_noop", broken)
    with pytest.raises(CancelError) as err:
        _cancel(broken_world)
    assert err.value.code == "internal_error"
    assert broken_world.mission.state is MissionState.RUNNING  # M13 rolled back
    assert not broken_world.mission.cancel_requested
    assert broken_world.tasks[broken_task] == "pending"
    assert broken_world.hook_failures == 1 and broken_world.opened == 2
    assert task_id != broken_task


# --------------------------------------------------------------------------- route

SETTINGS_ENV = {
    "ZOGO_ENV": "test",
    "ZOGO_AUTH_MODE": "local_test",
    "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
}
MISSION = uuid4()


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    roles = {"owner": Role.OWNER, "member": Role.MEMBER, "viewer": Role.VIEWER}

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        role = self.roles.get(subject)
        return [] if role is None else [Membership(TENANT, "Alpha", role)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"] if tenant_id == TENANT else []


class FakeCanceller:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, str, CancelActor, UUID, CancelCommand]] = []
        self.raises: CancelErrorCode | None = None
        self.completed = True

    def cancel(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult:
        self.calls.append((tenant_id, app_id, actor, mission_id, cmd))
        if self.raises is not None:
            raise CancelError(self.raises)
        state = MissionState.CANCELLED if self.completed else MissionState.RUNNING
        return CancelResult(mission_id, state, True, self.completed)


def _client(canceller: FakeCanceller | None) -> TestClient:
    app = create_app(
        load_settings(SETTINGS_ENV), auth_adapter=FakeAuth(), directory=FakeDirectory()
    )
    app.state.mission_canceller = canceller
    return TestClient(app)


def _post(client: TestClient, subject: str, body: dict[str, object] | None = None) -> object:
    return client.post(
        f"{API_PREFIX}/missions/{MISSION}/cancel",
        json=body,
        headers={"Authorization": f"Bearer {subject}", "X-Zogo-App": "cloud"},
    )


def test_route_200_when_completed_with_server_derived_actor() -> None:
    canceller = FakeCanceller()
    response = _post(_client(canceller), "member", {"reason": "done"})
    assert response.status_code == 200  # type: ignore[attr-defined]
    assert response.json() == {  # type: ignore[attr-defined]
        "mission_id": str(MISSION),
        "state": "cancelled",
        "cancel_requested": True,
    }
    tenant, app_id, actor, mission_id, cmd = canceller.calls[0]
    assert (tenant, app_id, mission_id, cmd.reason) == (TENANT, "cloud", MISSION, "done")
    assert (actor.identity.issuer, actor.identity.subject) == ("zogo-local", "member")


def test_route_202_when_an_action_is_in_flight_and_body_is_optional() -> None:
    canceller = FakeCanceller()
    canceller.completed = False
    response = _post(_client(canceller), "owner")
    assert response.status_code == 202  # type: ignore[attr-defined]
    assert response.json()["cancel_requested"] is True  # type: ignore[attr-defined]
    assert canceller.calls[0][4].reason is None


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("forbidden", 403),
        ("not_found", 404),
        ("mission_terminal", 409),
        ("reconciliation_required", 409),
        ("internal_error", 500),
    ],
)
def test_route_maps_service_errors(code: CancelErrorCode, status: int) -> None:
    canceller = FakeCanceller()
    canceller.raises = code
    response = _post(_client(canceller), "member")
    assert response.status_code == status  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == code  # type: ignore[attr-defined]


def test_route_503_feature_disabled_when_unwired() -> None:
    response = _post(_client(None), "owner")
    assert response.status_code == 503  # type: ignore[attr-defined]
    assert ErrorEnvelope.model_validate(response.json()).error.code == "feature_disabled"  # type: ignore[attr-defined]


@pytest.mark.parametrize("body", [{"reason": "x" * 501}, {"reason": "ok", "extra": 1}])
def test_route_rejects_invalid_body_without_calling_the_service(body: dict[str, object]) -> None:
    canceller = FakeCanceller()
    response = _post(_client(canceller), "member", body)
    assert response.status_code == 422  # type: ignore[attr-defined]
    assert canceller.calls == []


def test_route_rejects_client_supplied_tenant_id() -> None:
    canceller = FakeCanceller()
    response = _post(_client(canceller), "member", {"tenant_id": str(uuid4())})
    assert response.status_code == 422  # type: ignore[attr-defined]
    assert canceller.calls == []
