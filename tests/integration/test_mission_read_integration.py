"""Database tests for ``SqlMissionReader`` and ``create_tx_opener`` (task 12.2). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role). Missions are created through
``MissionService.create`` with the real ``create_tx_opener``, then read back through
``SqlMissionReader`` for the right tenant and app, another tenant and another app. A mission of
another scope must read as ``None``, exactly like a missing one. Membership is stubbed because
whether the app role may execute ``platform.memberships_for_subject`` is a deployment question.

Rows are committed under random tenants and ``mission_event`` rows are append-only by trigger, so
use a disposable or test database. The same revision chain must also upgrade without error 42P07
(the ``mission_idempotency_key_uq`` rename); ``test_migration_integration`` covers the upgrade.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.repositories.create_tx import SqlCreateTx, create_tx_opener
from mission_core.repositories.mission_read import SqlMissionReader
from mission_core.services.create_ports import CreateActor, CreateCommand, NewTask
from mission_core.services.mission_service import MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.verification_engine import RuleSpec
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Engine

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ACTOR = CreateActor(IdentityKey("iss", "sub"), "corr-read-001")
REGISTRY = MissionTypeRuleRegistry({(APP, "assessment"): [RuleSpec("r1", True, "v", "ok")]})


class _Tx(SqlCreateTx):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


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


def _create(engine: Engine, tenant: UUID) -> UUID:
    from contextlib import contextmanager

    from platform_core.db.transaction import scoped_transaction

    @contextmanager
    def opener() -> Iterator[_Tx]:
        with scoped_transaction(engine, tenant, APP) as session:
            yield _Tx(session, tenant, APP)

    assert create_tx_opener(engine, tenant, APP) is not None
    cmd = CreateCommand(
        mission_id=uuid4(),
        app_id=APP,
        mission_type="assessment",
        objective="read me back",
        request_hash="hash",
        idempotency_key=f"idem-{uuid4().hex[:12]}",
        deadline_seconds=3600,
        tasks=(NewTask("a", "t", "1"), NewTask("b", "t", "1", depends_on=("a",))),
    )
    return MissionService().create(opener, ACTOR, cmd, rule_registry=REGISTRY).mission.mission_id


def test_reader_returns_mission_tasks_events_and_scope_isolation(engine: Engine) -> None:
    tenant, other_tenant = new_demo_tenant(engine), new_demo_tenant(engine)
    mission_id = _create(engine, tenant)
    reader = SqlMissionReader(engine)

    detail = reader.get_mission(tenant, APP, mission_id)
    assert detail is not None
    assert (detail.state, detail.app_id, detail.cancel_requested) == ("queued", APP, False)
    assert [task.name for task in detail.tasks] == ["a", "b"]
    assert len(detail.tasks[1].depends_on) == 1

    events = reader.list_events(tenant, APP, mission_id, 0, 50)
    assert events is not None and [e.event_type for e in events] == ["mission_created"]
    assert reader.list_events(tenant, APP, mission_id, events[0].sequence, 50) == []
    assert reader.list_evidence(tenant, APP, mission_id, None, 50) == []

    # Another tenant and another app read the mission as missing, never as forbidden.
    assert reader.get_mission(other_tenant, APP, mission_id) is None
    assert reader.get_mission(tenant, "home", mission_id) is None
    assert reader.list_events(other_tenant, APP, mission_id, 0, 50) is None
    assert reader.list_evidence(tenant, "home", mission_id, None, 50) is None
    assert reader.get_mission(tenant, APP, uuid4()) is None
