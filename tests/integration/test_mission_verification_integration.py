"""Database tests for verification and the terminal guard (task 11.4). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role), which may be the Supabase
session pooler. Every test runs in one transaction that is rolled back. The store opens a
SAVEPOINT-joined session on that connection, switches to ``zogo_app_cloud`` with ``SET LOCAL ROLE``
(so RLS and the insert-only grants apply) and sets tenant and app with ``set_config(..., true)``.
Nothing is committed and nothing is set at session level.

They prove, against the real trigger ``trg_mission_succeeded_guard``, that a failed, skipped or
missing required check, an optional-only snapshot and an empty snapshot leave the mission out of
``succeeded``, that the outcome of ``VerificationService`` agrees with the trigger, and that a
direct ``UPDATE ... SET state = 'succeeded'`` is refused.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState
from mission_core.repositories.create_tx import SqlCreateTx
from mission_core.repositories.verification_store import SqlVerificationStore
from mission_core.services.create_ports import CreateActor, CreateCommand, CreateTx
from mission_core.services.mission_service import MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.runner_ports import MissionView
from mission_core.services.verification_engine import (
    RuleSpec,
    VerificationContext,
    VerificationService,
    VerifierResult,
)
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
RAISE_EXCEPTION = "P0001"

_MISSION = (
    "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
    "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
    "request_hash, deadline_at) VALUES (:m, :t, :a, 'reference_noop', 'objective', "
    "'verifying', 'none', 'iss', 'sub', 'corr', :key, 'hash', now() + interval '1 day')"
)
_RULE = (
    "INSERT INTO platform.mission_required_rule (mission_id, tenant_id, app_id, rule_id, "
    "required, verifier, expected) VALUES (:m, :t, :a, :rule, :required, :verifier, "
    "CAST(:expected AS json))"
)
_EVIDENCE = (
    "INSERT INTO platform.evidence_item (evidence_id, tenant_id, app_id, mission_id, label, "
    "provenance) VALUES (:e, :t, :a, :m, :label, '{}'::json)"
)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    try:
        with eng.connect() as conn:
            present = conn.execute(
                text("SELECT to_regclass('platform.verification_check')")
            ).scalar()
            conn.rollback()
        if present is None:
            pytest.fail(
                "platform.verification_check is missing: run alembic upgrade head", pytrace=False
            )
        yield eng
    finally:
        eng.dispose()


class Rig:
    """One rolled-back transaction, one tenant, one app role."""

    def __init__(self, conn: Connection, tenant: UUID) -> None:
        self.conn = conn
        self.tenant = tenant
        self.conn.execute(
            text(
                "SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"
            ),
            {"t": str(self.tenant), "a": APP},
        )
        self.conn.exec_driver_sql(f"SET LOCAL ROLE {ROLE}")

    @contextmanager
    def opener(self) -> Iterator[Session]:
        with Session(bind=self.conn, join_transaction_mode="create_savepoint") as session:
            yield session
            # Release the savepoint. Closing a session without commit rolls its savepoint back,
            # which silently discarded every saved check (the outer transaction is still
            # rolled back by the rig).
            session.commit()

    def store(self) -> SqlVerificationStore:
        return SqlVerificationStore(self.opener, self.tenant, APP)

    def mission(self, rules: list[tuple[str, bool, str]]) -> UUID:
        mission = uuid4()
        params = {"m": mission, "t": self.tenant, "a": APP}
        self.conn.execute(text(_MISSION), {**params, "key": f"k-{uuid4().hex}"})
        for rule_id, required, verifier in rules:
            self.conn.execute(
                text(_RULE),
                {
                    **params,
                    "rule": rule_id,
                    "required": required,
                    "verifier": verifier,
                    "expected": '"ok"',
                },
            )
        return mission

    def add_rule(self, mission: UUID, rule_id: str, required: bool = True) -> None:
        self.conn.execute(
            text(_RULE),
            {
                "m": mission,
                "t": self.tenant,
                "a": APP,
                "rule": rule_id,
                "required": required,
                "verifier": "v",
                "expected": '"ok"',
            },
        )

    def evidence(self, mission: UUID, label: str = "observed") -> UUID:
        evidence_id = uuid4()
        self.conn.execute(
            text(_EVIDENCE),
            {"e": evidence_id, "t": self.tenant, "a": APP, "m": mission, "label": label},
        )
        return evidence_id

    def view(self, mission: UUID) -> MissionView:
        return MissionView(
            mission_id=mission,
            tenant_id=self.tenant,
            app_id=APP,
            mission_type="reference_noop",
            objective="objective",
            state=MissionState.VERIFYING,
            version=1,
            deadline_at=datetime(2030, 1, 1, tzinfo=UTC),
            correlation_id="corr",
        )

    def to_succeeded(self, mission: UUID) -> str | None:
        """The direct UPDATE the application must never be able to use to skip verification."""
        self.conn.exec_driver_sql("SAVEPOINT attempt")
        try:
            self.conn.execute(
                text(
                    "UPDATE platform.mission SET state = 'succeeded', version = 2 "
                    "WHERE mission_id = :m"
                ),
                {"m": mission},
            )
        except DBAPIError as exc:
            self.conn.exec_driver_sql("ROLLBACK TO SAVEPOINT attempt")
            return str(getattr(exc.orig, "sqlstate", None))
        self.conn.exec_driver_sql("RELEASE SAVEPOINT attempt")
        return None

    def state(self, mission: UUID) -> str:
        return str(
            self.conn.execute(
                text("SELECT state FROM platform.mission WHERE mission_id = :m"), {"m": mission}
            ).scalar_one()
        )

    def verify(self, mission: UUID, verifiers: dict[str, Any]) -> Any:
        service = VerificationService(self.store(), verifiers, timeout_seconds=5)
        return asyncio.run(service.verify(self.view(mission)))


@contextmanager
def _rig(engine: Engine) -> Iterator[Rig]:
    conn = engine.connect()
    trans = conn.begin()
    try:
        yield Rig(conn, new_demo_tenant(engine))
    finally:
        trans.rollback()
        conn.close()


class _Returns:
    def __init__(self, result: VerifierResult | Exception) -> None:
        self.result = result

    async def verify(self, ctx: VerificationContext) -> VerifierResult:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _passing(rig: Rig, mission: UUID) -> _Returns:
    return _Returns(VerifierResult("ok", (rig.evidence(mission),)))


def test_direct_update_to_succeeded_is_refused_without_checks(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v")])
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION
        assert rig.state(mission) == "verifying"


def test_empty_snapshot_is_refused_even_after_verification(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([])
        outcome = rig.verify(mission, {})
        assert outcome.required_check_incomplete and not outcome.every_required_passed
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION


def test_failed_required_check_prevents_succeeded(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v")])
        evidence = rig.evidence(mission)
        outcome = rig.verify(mission, {"v": _Returns(VerifierResult("bad", (evidence,)))})
        assert outcome.any_required_failed and not outcome.every_required_passed
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION
        assert rig.state(mission) == "verifying"


@pytest.mark.parametrize("kind", ["error", "unregistered", "no_observed_evidence"])
def test_skipped_or_unproven_required_check_prevents_succeeded(engine: Engine, kind: str) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v")])
        verifiers: dict[str, Any] = {}
        if kind == "error":
            verifiers = {"v": _Returns(RuntimeError("down"))}
        elif kind == "no_observed_evidence":
            reported = rig.evidence(mission, "reported")
            verifiers = {"v": _Returns(VerifierResult("ok", (reported,)))}
        outcome = rig.verify(mission, verifiers)
        assert not outcome.every_required_passed
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION


def test_missing_required_check_prevents_succeeded(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v")])
        assert rig.verify(mission, {"v": _passing(rig, mission)}).every_required_passed
        rig.add_rule(mission, "r2")  # a required rule that never gets a verification_check
        assert "r2" not in rig.store().load_checks(mission)
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION
        assert rig.state(mission) == "verifying"


def test_all_required_passed_allows_succeeded_and_optional_failure_does_not_block(
    engine: Engine,
) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v"), ("r2", False, "w")])
        outcome = rig.verify(
            mission,
            {
                "v": _passing(rig, mission),
                "w": _Returns(VerifierResult("bad", (rig.evidence(mission),))),
            },
        )
        assert outcome.every_required_passed
        results = {c.rule_id: c.result for c in rig.store().load_checks(mission).values()}
        assert results == {"r1": "passed", "r2": "failed"}
        assert rig.to_succeeded(mission) is None
        assert rig.state(mission) == "succeeded"


class _MemberTx(SqlCreateTx):
    """Membership is stubbed: whether the app role may execute the lookup is a deployment fact."""

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


def _create_with_snapshot(rig: Rig, key: str) -> tuple[UUID, bool]:
    """Create through the real ``SqlCreateTx``; the snapshot comes from the registry."""

    registry = MissionTypeRuleRegistry(
        {
            (APP, "reference_noop"): [
                RuleSpec("r1", True, "v", "ok"),
                RuleSpec("r2", False, "w", "ok"),
            ]
        }
    )

    @contextmanager
    def open_tx() -> Iterator[CreateTx]:
        with rig.opener() as session:
            yield _MemberTx(session, rig.tenant, APP)

    result = MissionService().create(
        open_tx,
        CreateActor(IdentityKey("iss", "sub"), "corr-verif-1"),
        CreateCommand(
            mission_id=uuid4(),
            app_id=APP,
            mission_type="reference_noop",
            objective="verify",
            request_hash="hash",
            idempotency_key=key,
            deadline_seconds=3600,
        ),
        rule_registry=registry,
    )
    return result.mission.mission_id, result.replay


def test_created_mission_has_snapshot_rows_once_and_can_reach_succeeded(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission, replay = _create_with_snapshot(rig, "idem-key-1")
        assert replay is False
        assert _create_with_snapshot(rig, "idem-key-1") == (mission, True)  # no duplicate rows
        rules = {r.rule_id: r.required for r in rig.store().load_rules(mission)}
        assert rules == {"r1": True, "r2": False}
        outcome = rig.verify(mission, {"v": _passing(rig, mission), "w": _passing(rig, mission)})
        assert outcome.every_required_passed
        assert rig.to_succeeded(mission) is None
        assert rig.state(mission) == "succeeded"


def test_created_mission_without_passed_checks_cannot_succeed(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission, _ = _create_with_snapshot(rig, "idem-key-1")
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION


def test_a_check_is_final_and_a_second_verification_does_not_overwrite_it(engine: Engine) -> None:
    with _rig(engine) as rig:
        mission = rig.mission([("r1", True, "v")])
        evidence = rig.evidence(mission)
        first = rig.verify(mission, {"v": _Returns(VerifierResult("bad", (evidence,)))})
        second = rig.verify(mission, {"v": _passing(rig, mission)})
        assert first.any_required_failed and second.any_required_failed
        assert rig.to_succeeded(mission) == RAISE_EXCEPTION
