"""Mission service creation and transition tests (no database; the SQL path is integration)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState, ScopeViolationError, Trigger
from mission_core.domain.transitions import GuardInputs
from mission_core.services.create_ports import (
    CreateActor,
    CreateCommand,
    CreateError,
    CreateTx,
    NewTask,
    StoredMission,
)
from mission_core.services.mission_service import MissionRecord, MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.verification_engine import RuleSpec


def test_apply_transition_increments_version() -> None:
    mission = MissionRecord(uuid4(), MissionState.QUEUED, 1, "hash")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    next_record = MissionService().apply_transition(
        mission,
        Trigger.CLAIM,
        GuardInputs(now=now, deadline_at=now + timedelta(hours=1)),
    )
    assert next_record.state == MissionState.PLANNING
    assert next_record.version == 2


RULES = (
    RuleSpec("r1", True, "v1", {"ok": True}),
    RuleSpec("r2", False, "v2", "x"),
)
REGISTRY = MissionTypeRuleRegistry({("cloud", "assessment"): RULES})
TENANT = uuid4()
ACTOR = CreateActor(IdentityKey("https://issuer", "user-1"), "corr-0001")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class World:
    """In-memory tables. A failing transaction restores the snapshot taken at its start."""

    missions: dict[str, StoredMission] = field(default_factory=dict)
    states: dict[UUID, MissionState] = field(default_factory=dict)
    rules: dict[tuple[UUID, str], RuleSpec] = field(default_factory=dict)
    tasks: list[tuple[UUID, str, str]] = field(default_factory=list)
    idempotency: dict[str, UUID] = field(default_factory=dict)
    dispatch: list[UUID] = field(default_factory=list)
    events: list[tuple[UUID, str, dict[str, object], str]] = field(default_factory=list)
    audits: list[tuple[UUID, str, dict[str, object]]] = field(default_factory=list)
    role: str | None = "member"
    fail_at: str | None = None
    race_winner: StoredMission | None = None  # inserted by "another transaction" before our insert


class FakeCreateTx:
    def __init__(self, world: World, app_id: str = "cloud") -> None:
        self.w = world
        self.tenant_id = TENANT
        self.app_id = app_id

    def _maybe_fail(self, step: str) -> None:
        if self.w.fail_at == step:
            raise RuntimeError(f"db down at {step}")

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.w.role

    def find_by_key(self, idempotency_key: str) -> StoredMission | None:
        return self.w.missions.get(idempotency_key)

    def lock_and_count_active(self) -> int:
        terminal = {MissionState.SUCCEEDED, MissionState.FAILED, MissionState.CANCELLED}
        return sum(1 for s in self.w.states.values() if s not in terminal)

    def insert_mission(
        self, cmd: CreateCommand, actor: CreateActor, correlation_id: str
    ) -> StoredMission | None:
        if self.w.race_winner is not None:
            self.w.missions[cmd.idempotency_key] = self.w.race_winner
            return None
        if cmd.idempotency_key in self.w.missions:
            return None
        self._maybe_fail("mission")
        stored = StoredMission(
            cmd.mission_id, cmd.mission_type, cmd.app_id, MissionState.QUEUED, 1,
            cmd.request_hash, correlation_id, NOW, NOW + timedelta(seconds=cmd.deadline_seconds),
        )  # fmt: skip
        self.w.missions[cmd.idempotency_key] = stored
        self.w.states[stored.mission_id] = stored.state
        return stored

    def snapshot_rules(self, mission_id: UUID, rules: tuple[RuleSpec, ...]) -> None:
        self._maybe_fail("rules")
        for rule in rules:
            self.w.rules.setdefault((mission_id, rule.rule_id), rule)

    def insert_tasks(
        self, mission_id: UUID, correlation_id: str, tasks: tuple[NewTask, ...]
    ) -> None:
        self._maybe_fail("tasks")
        self.w.tasks.extend((mission_id, t.name, correlation_id) for t in tasks)

    def insert_idempotency(self, cmd: CreateCommand) -> None:
        self._maybe_fail("idempotency")
        self.w.idempotency[cmd.idempotency_key] = cmd.mission_id

    def insert_dispatch(self, mission_id: UUID) -> None:
        self._maybe_fail("dispatch")
        self.w.dispatch.append(mission_id)

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: CreateActor
    ) -> None:
        self._maybe_fail("event")
        self.w.events.append((mission_id, event_type, payload, actor.correlation_id))

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: CreateActor,
    ) -> None:
        self._maybe_fail("audit")
        self.w.audits.append((mission_id, action, payload))


def _opener(world: World, app_id: str = "cloud"):  # type: ignore[no-untyped-def]
    @contextmanager
    def open_tx() -> Iterator[CreateTx]:
        snapshot = deepcopy(
            (world.missions, world.states, world.rules, world.tasks, world.idempotency)
            + (world.dispatch, world.events, world.audits)
        )
        try:
            yield FakeCreateTx(world, app_id)
        except BaseException:
            (
                world.missions, world.states, world.rules, world.tasks, world.idempotency,
                world.dispatch, world.events, world.audits,
            ) = snapshot  # fmt: skip
            raise

    return open_tx


def _cmd(
    request_hash: str = "hash",
    mission_type: str = "assessment",
    key: str = "idem-key-1",
    **kw: object,
) -> CreateCommand:
    base: dict[str, object] = {
        "mission_id": uuid4(),
        "app_id": "cloud",
        "mission_type": mission_type,
        "objective": "check the fleet",
        "request_hash": request_hash,
        "idempotency_key": key,
        "deadline_seconds": 3600,
    }
    base.update(kw)
    return CreateCommand(**base)  # type: ignore[arg-type]


def _create(world: World, cmd: CreateCommand, registry: MissionTypeRuleRegistry = REGISTRY):  # type: ignore[no-untyped-def]
    return MissionService().create(_opener(world), ACTOR, cmd, rule_registry=registry)


def _row_count(w: World) -> int:
    return (
        len(w.missions) + len(w.rules) + len(w.tasks) + len(w.idempotency)
        + len(w.dispatch) + len(w.events) + len(w.audits)
    )  # fmt: skip


def test_create_writes_one_row_set_in_one_transaction() -> None:
    w = World()
    result = _create(
        w, _cmd(tasks=(NewTask("a", "t", "1"), NewTask("b", "t", "1", depends_on=("a",))))
    )
    mid = result.mission.mission_id
    assert not result.replay and result.mission.state is MissionState.QUEUED
    assert list(w.missions) == ["idem-key-1"] and w.idempotency == {"idem-key-1": mid}
    assert w.dispatch == [mid]
    assert {r for (m, r) in w.rules if m == mid} == {"r1", "r2"}
    assert [t[1] for t in w.tasks] == ["a", "b"]
    assert {t[2] for t in w.tasks} == {result.mission.correlation_id}  # R1.8
    assert [e[1] for e in w.events] == ["mission_created"]
    assert w.events[0][3] == ACTOR.correlation_id
    assert [a[1] for a in w.audits] == ["mission_created"]
    assert w.events[0][2]["task_count"] == 2
    assert w.events[0][2]["required_rule_count"] == 1


def test_create_is_idempotent_for_same_request() -> None:
    w = World()
    first = _create(w, _cmd())
    rows = _row_count(w)
    second = _create(w, _cmd())
    assert not first.replay and second.replay
    assert first.mission == second.mission
    assert _row_count(w) == rows  # R2.3: a replay inserts zero rows


def test_create_rejects_conflicting_request_hash_without_writes() -> None:
    w = World()
    _create(w, _cmd("hash-a"))
    rows = _row_count(w)
    with pytest.raises(CreateError) as err:
        _create(w, _cmd("hash-b"))
    assert err.value.code == "idempotency_key_conflict"
    assert _row_count(w) == rows


def test_lost_insert_race_replays_the_winner_or_conflicts() -> None:
    winner = StoredMission(
        uuid4(), "assessment", "cloud", MissionState.QUEUED, 1, "hash", "corr-0002", NOW, NOW
    )
    w = World(race_winner=winner)
    result = _create(w, _cmd("hash"))
    assert result.replay and result.mission == winner and _row_count(w) == 1  # only the winner
    w2 = World(race_winner=winner)
    with pytest.raises(CreateError) as err:
        _create(w2, _cmd("other"))
    assert err.value.code == "idempotency_key_conflict"


def test_same_key_in_another_scope_is_a_separate_mission() -> None:
    a, b = World(), World()
    assert _create(a, _cmd()).mission.mission_id != _create(b, _cmd()).mission.mission_id


@pytest.mark.parametrize(
    "step", ["mission", "rules", "tasks", "idempotency", "dispatch", "event", "audit"]
)
def test_any_failing_insert_rolls_back_every_row(step: str) -> None:
    w = World(fail_at=step)
    with pytest.raises(RuntimeError):
        _create(w, _cmd(tasks=(NewTask("a", "t", "1"),)))
    assert _row_count(w) == 0 and w.states == {}


def test_unknown_or_ruleless_type_is_invalid_and_writes_nothing() -> None:
    w = World()
    optional_only = MissionTypeRuleRegistry({("cloud", "opt"): [RuleSpec("o", False, "v", 1)]})
    with pytest.raises(ValueError, match="invalid_mission_type"):
        _create(w, _cmd(mission_type="nope"))
    with pytest.raises(CreateError) as err:
        _create(w, _cmd(mission_type="opt"), optional_only)
    assert err.value.code == "invalid_mission_type" and _row_count(w) == 0


@pytest.mark.parametrize("role", ["viewer", None])
def test_role_outside_member_admin_owner_is_forbidden(role: str | None) -> None:
    w = World(role=role)
    with pytest.raises(CreateError) as err:
        _create(w, _cmd())
    assert err.value.code == "forbidden" and _row_count(w) == 0


@pytest.mark.parametrize("role", ["member", "admin", "owner"])
def test_member_roles_may_create(role: str) -> None:
    assert not _create(World(role=role), _cmd()).replay


def test_quota_counts_only_non_terminal_missions() -> None:
    w = World()
    for n in range(2):
        _create(w, _cmd(key=f"idem-key-{n}", max_active_missions=2))
    with pytest.raises(CreateError) as err:
        _create(w, _cmd(key="idem-key-9", max_active_missions=2))
    assert err.value.code == "mission_quota_exceeded"
    first = next(iter(w.states))
    w.states[first] = MissionState.SUCCEEDED
    assert not _create(w, _cmd(key="idem-key-9", max_active_missions=2)).replay


def test_replay_wins_over_quota() -> None:
    w = World()
    _create(w, _cmd(max_active_missions=1))
    assert _create(w, _cmd(max_active_missions=1)).replay


@pytest.mark.parametrize(
    "change",
    [
        {"key": "short"},
        {"key": "has space in it"},
        {"objective": ""},
        {"objective": "x" * 2001},
        {"deadline_seconds": 0},
        {"tasks": (NewTask("a", "t", "1"), NewTask("a", "t", "1"))},
        {"tasks": (NewTask("a", "t", "1", depends_on=("zzz",)),)},
        {"tasks": (NewTask("a", "t", "1", depends_on=("a",)),)},
    ],
)
def test_invalid_input_is_validation_error(change: dict[str, Any]) -> None:
    w = World()
    with pytest.raises(CreateError) as err:
        _create(w, _cmd(**change))
    assert err.value.code == "validation_error" and _row_count(w) == 0


def test_invalid_correlation_id_is_validation_error() -> None:
    bad = CreateActor(ACTOR.identity, "bad id!")
    with pytest.raises(CreateError) as err:
        MissionService().create(_opener(World()), bad, _cmd(), rule_registry=REGISTRY)
    assert err.value.code == "validation_error"


def test_command_app_must_match_the_transaction_app() -> None:
    w = World()
    with pytest.raises(ScopeViolationError):
        MissionService().create(_opener(w, "home"), ACTOR, _cmd(), rule_registry=REGISTRY)
    assert _row_count(w) == 0
