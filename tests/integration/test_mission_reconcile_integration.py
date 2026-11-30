"""Database tests for ``MissionService.reconcile`` and ``SqlReconcileTx`` (task 8.4).`n`nThe USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Seed rows and assertions use
that role. The service's own transactions run through ``scoped_transaction`` and then
``SET LOCAL ROLE zogo_app_cloud``, so RLS and the column grants apply. Membership is stubbed,
because whether the app role may execute ``platform.memberships_for_subject`` is a deployment
question these tests do not answer.

Rows are committed under a random tenant. ``mission_event`` and ``audit_event`` are append-only by
trigger, so those rows stay behind. Use a disposable or test database.
"""

# ruff: noqa: S608, E501
from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.domain.reconcile import ReconcileAction, state_digest
from mission_core.repositories.reconcile_tx import SqlReconcileTx
from mission_core.services.mission_service import MissionService
from mission_core.services.reconcile_ports import (
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileTx,
)
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
EXPECTED = {"applied": True, "operation": "restart"}
ACTOR = ReconcileActor(IdentityKey("iss", "ada"), "corr-r")
_ROW_TABLES = (
    "evidence_item",
    "action_receipt",
    "action_intent",
    "approval",
    "mission_task",
    "mission",
)


class _Tx(SqlReconcileTx):
    role: str | None = "admin"

    def membership_role(self, issuer: str, subject: str) -> str | None:
        return self.role


def _opener(
    engine: Engine, tenant: UUID, role: str | None = "admin"
) -> Callable[[], AbstractContextManager[ReconcileTx]]:
    @contextmanager
    def opener() -> Iterator[ReconcileTx]:
        with scoped_transaction(engine, tenant, APP) as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            tx = _Tx(session, tenant, APP)
            tx.role = role
            yield tx

    return opener


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def tenant(engine: Engine) -> Iterator[UUID]:
    tenant_id = new_demo_tenant(engine)
    try:
        yield tenant_id
    finally:
        with engine.begin() as conn:
            for table in _ROW_TABLES:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                    {"t": str(tenant_id)},
                )


def _seed(
    engine: Engine, tenant: UUID, *, reason: str = "unresolved_action", intent: bool = True
) -> tuple[UUID, UUID, UUID | None]:
    mission, task = uuid4(), uuid4()
    intent_id = uuid4() if intent else None
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 't', 'restart a service', 'needs_attention', :r, 'iss', "
                "'sub', 'corr', :key, 'hash', now() + interval '1 day')"
            ),
            {"m": str(mission), "t": str(tenant), "a": APP, "r": reason, "key": uuid4().hex},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, "
                "name, tool_name, tool_version, status, attempt_count, idempotent_safe, "
                "correlation_id, input_ref) VALUES (CAST(:i AS uuid), CAST(:m AS uuid), "
                "CAST(:t AS uuid), :a, 'restart', 'cloud_restart', '1', 'needs_attention', 1, "
                'false, \'corr\', \'{"v"\\:1,"seq"\\:0,"input":{"name":"api"}}\')'
            ),
            {"i": str(task), "m": str(mission), "t": str(tenant), "a": APP},
        )
        if intent_id is not None:
            conn.execute(
                text(
                    "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, "
                    "mission_id, task_id, idempotency_key, action_hash, target, operation, "
                    "status, expected_state) VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :a, "
                    "CAST(:m AS uuid), CAST(:k AS uuid), :key, :h, 'service/api', 'restart', "
                    "'unresolved', CAST(:e AS json))"
                ),
                {
                    "i": str(intent_id),
                    "t": str(tenant),
                    "a": APP,
                    "m": str(mission),
                    "k": str(task),
                    "key": f"{mission}:{task}:0",
                    "h": "a" * 64,
                    "e": json.dumps(EXPECTED),
                },
            )
    return mission, task, intent_id


def _evidence(
    engine: Engine,
    tenant: UUID,
    mission: UUID,
    intent: UUID,
    *,
    applied: bool,
    label: str = "observed",
) -> UUID:
    evidence_id = uuid4()
    observed = EXPECTED if applied else {"applied": False}
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.evidence_item (evidence_id, tenant_id, app_id, mission_id, "
                "label, source, locator, checksum, provenance) VALUES (CAST(:e AS uuid), "
                "CAST(:t AS uuid), :a, CAST(:m AS uuid), :l, 'operator', 'svc/api', :c, "
                "CAST(:p AS json))"
            ),
            {
                "e": str(evidence_id),
                "t": str(tenant),
                "a": APP,
                "m": str(mission),
                "l": label,
                "c": "c" * 64,
                "p": json.dumps(
                    {"intent_id": str(intent), "observed_sha256": state_digest(observed)}
                ),
            },
        )
    return evidence_id


def _one(engine: Engine, sql: str, **params: object) -> object:
    with engine.connect() as conn:
        value = conn.execute(text(sql), params).scalar_one()
        conn.rollback()
    return value


def _reconcile(
    engine: Engine,
    tenant: UUID,
    mission: UUID,
    action: ReconcileAction,
    evidence: tuple[UUID, ...] = (),
    role: str | None = "admin",
) -> object:
    return MissionService().reconcile(
        _opener(engine, tenant, role), ACTOR, mission, ReconcileCommand(action, "checked", evidence)
    )


def test_resume_persists_the_retry_marker_and_events(engine: Engine, tenant: UUID) -> None:
    mission, task, intent = _seed(engine, tenant)
    assert intent is not None
    ev = _evidence(engine, tenant, mission, intent, applied=False)
    _reconcile(engine, tenant, mission, ReconcileAction.RESUME, (ev,))
    assert (
        _one(
            engine,
            "SELECT state FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=str(mission),
        )
        == "running"
    )
    assert (
        _one(
            engine,
            "SELECT status FROM platform.action_intent WHERE intent_id = CAST(:i AS uuid)",
            i=str(intent),
        )
        == "confirmed_not_applied"
    )
    assert (
        _one(
            engine,
            "SELECT status FROM platform.mission_task WHERE task_id = CAST(:t AS uuid)",
            t=str(task),
        )
        == "pending"
    )
    envelope = json.loads(
        str(
            _one(
                engine,
                "SELECT input_ref FROM platform.mission_task WHERE task_id = CAST(:t AS uuid)",
                t=str(task),
            )
        )
    )
    assert envelope["retry"] == 1 and envelope["input"] == {"name": "api"}
    assert (
        _one(
            engine,
            "SELECT count(*) FROM platform.mission_event WHERE mission_id = CAST(:m AS uuid) AND event_type = 'reconciled'",
            m=str(mission),
        )
        == 1
    )
    assert (
        _one(
            engine,
            "SELECT count(*) FROM platform.audit_event WHERE mission_id = CAST(:m AS uuid) AND action = 'reconciled'",
            m=str(mission),
        )
        == 1
    )


def test_confirm_applied_needs_observed_evidence_that_shows_the_effect(
    engine: Engine, tenant: UUID
) -> None:
    mission, task, intent = _seed(engine, tenant)
    assert intent is not None
    wrong = _evidence(engine, tenant, mission, intent, applied=False)
    with pytest.raises(ReconcileError) as err:
        _reconcile(engine, tenant, mission, ReconcileAction.CONFIRM_APPLIED, (wrong,))
    assert err.value.code == "reconciliation_evidence_required"
    reported = _evidence(engine, tenant, mission, intent, applied=True, label="reported")
    with pytest.raises(ReconcileError):
        _reconcile(engine, tenant, mission, ReconcileAction.CONFIRM_APPLIED, (reported,))
    good = _evidence(engine, tenant, mission, intent, applied=True)
    _reconcile(engine, tenant, mission, ReconcileAction.CONFIRM_APPLIED, (good,))
    assert (
        _one(
            engine,
            "SELECT state FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=str(mission),
        )
        == "verifying"
    )
    assert (
        _one(
            engine,
            "SELECT status FROM platform.mission_task WHERE task_id = CAST(:t AS uuid)",
            t=str(task),
        )
        == "succeeded"
    )


def test_evidence_of_another_tenant_or_mission_is_refused(engine: Engine, tenant: UUID) -> None:
    mission, _, intent = _seed(engine, tenant)
    assert intent is not None
    other_tenant = new_demo_tenant(engine)
    other_mission, _, other_intent = _seed(engine, other_tenant)
    try:
        assert other_intent is not None
        foreign = _evidence(engine, other_tenant, other_mission, other_intent, applied=False)
        with pytest.raises(ReconcileError) as err:
            _reconcile(engine, tenant, mission, ReconcileAction.RESUME, (foreign,))
        assert err.value.code == "reconciliation_evidence_required"
        with pytest.raises(ReconcileError) as missing:  # another tenant's mission is invisible
            _reconcile(engine, tenant, other_mission, ReconcileAction.CANCEL)
        assert missing.value.code == "not_found"
    finally:
        with engine.begin() as conn:
            for table in _ROW_TABLES:
                conn.execute(
                    text(f"DELETE FROM platform.{table} WHERE tenant_id = CAST(:t AS uuid)"),
                    {"t": str(other_tenant)},
                )


def test_member_is_forbidden_and_a_second_reconcile_conflicts(engine: Engine, tenant: UUID) -> None:
    mission, _, _ = _seed(engine, tenant)
    with pytest.raises(ReconcileError) as err:
        _reconcile(engine, tenant, mission, ReconcileAction.CANCEL, role="member")
    assert err.value.code == "forbidden"
    _reconcile(engine, tenant, mission, ReconcileAction.MARK_FAILED)
    with pytest.raises(ReconcileError) as again:
        _reconcile(engine, tenant, mission, ReconcileAction.MARK_FAILED)
    assert again.value.code == "mission_not_in_needs_attention"


def test_terminal_hook_failed_resume_resets_the_counter_without_evidence(
    engine: Engine, tenant: UUID
) -> None:
    mission, task, _ = _seed(engine, tenant, reason="terminal_hook_failed", intent=False)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE platform.mission SET terminal_hook_failures = 3, version = version + 1 "
                "WHERE mission_id = CAST(:m AS uuid)"
            ),
            {"m": str(mission)},
        )
    with pytest.raises(ReconcileError) as err:
        _reconcile(engine, tenant, mission, ReconcileAction.CONFIRM_APPLIED)
    assert err.value.code == "reconcile_action_not_applicable"
    _reconcile(engine, tenant, mission, ReconcileAction.RESUME)
    assert (
        _one(
            engine,
            "SELECT terminal_hook_failures FROM platform.mission WHERE mission_id = CAST(:m AS uuid)",
            m=str(mission),
        )
        == 0
    )
    assert (
        _one(
            engine,
            "SELECT status FROM platform.mission_task WHERE task_id = CAST(:t AS uuid)",
            t=str(task),
        )
        == "needs_attention"
    )
