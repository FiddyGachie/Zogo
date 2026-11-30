"""EvidenceService against PostgreSQL (task 9.1). For the user to run; not run by the agent.

Needs ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role), a migrated database, and the shared
guard in tests/conftest.py. Pooler compatible: one transaction per test, ``SET LOCAL ROLE`` to a
NOLOGIN app role, ``set_config(..., true)`` for tenant and app, rolled back at the end.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest
from mission_core.repositories.evidence import SqlEvidenceRepository
from mission_core.services.evidence_service import (
    EvidenceError,
    EvidenceInput,
    EvidenceLabel,
    EvidenceService,
)
from platform_core.db.engine import normalize_database_url
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from platform_core.storage.memory import InMemoryStorageAdapter
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.integration_support import create_test_engine, seed_mission

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is required for integration tests")
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    yield eng
    eng.dispose()


@contextmanager
def _session(engine: Engine, tenant: UUID, app: str) -> Iterator[Session]:
    session = Session(engine)
    session.begin()
    try:
        session.execute(
            text(
                "SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"
            ),
            {"t": str(tenant), "a": app},
        )
        session.execute(text(f"SET LOCAL ROLE zogo_app_{app}"))  # noqa: S608 - fixed allow-list
        yield session
    finally:
        session.rollback()
        session.close()


def _ctx(tenant: UUID, app: str) -> RequestContext:
    return RequestContext("sub", "iss", tenant, "t", app, Role.MEMBER, "corr")


def _mission(session: Session, tenant: UUID, app: str) -> UUID:
    mission = uuid4()
    seed_mission(session, mission, tenant, app)
    return mission


def test_add_dispute_and_stale_round_trip_leave_original_row_unchanged(engine: Engine) -> None:
    tenant = uuid4()
    with _session(engine, tenant, "cloud") as session:
        mission = _mission(session, tenant, "cloud")
        svc = EvidenceService(
            SqlEvidenceRepository(session, tenant, "cloud"), InMemoryStorageAdapter()
        )
        ctx = _ctx(tenant, "cloud")
        original = svc.add(ctx, mission, EvidenceInput(EvidenceLabel.REPORTED, "ticket", "T-1"))
        before = SqlEvidenceRepository(session, tenant, "cloud").get(mission, original.evidence_id)
        disputed = svc.dispute(ctx, mission, original.evidence_id, "wrong")
        repo = SqlEvidenceRepository(session, tenant, "cloud")
        assert repo.get(mission, original.evidence_id) == before
        assert repo.get(mission, disputed.evidence_id) is not None
        assert disputed.provenance["disputes_evidence_id"] == str(original.evidence_id)


def test_missing_provenance_stores_no_row(engine: Engine) -> None:
    tenant = uuid4()
    with _session(engine, tenant, "cloud") as session:
        mission = _mission(session, tenant, "cloud")
        svc = EvidenceService(
            SqlEvidenceRepository(session, tenant, "cloud"), InMemoryStorageAdapter()
        )
        with pytest.raises(EvidenceError):
            svc.add(_ctx(tenant, "cloud"), mission, EvidenceInput(EvidenceLabel.REPORTED, "", ""))
        assert SqlEvidenceRepository(session, tenant, "cloud").list_for_mission(mission) == []


def test_other_tenant_and_other_app_see_no_evidence(engine: Engine) -> None:
    tenant, other = uuid4(), uuid4()
    with _session(engine, tenant, "cloud") as session:
        mission = _mission(session, tenant, "cloud")
        svc = EvidenceService(
            SqlEvidenceRepository(session, tenant, "cloud"), InMemoryStorageAdapter()
        )
        row = svc.add(
            _ctx(tenant, "cloud"), mission, EvidenceInput(EvidenceLabel.REPORTED, "s", "l")
        )
        assert SqlEvidenceRepository(session, other, "cloud").get(mission, row.evidence_id) is None
        assert SqlEvidenceRepository(session, tenant, "home").get(mission, row.evidence_id) is None


def test_update_of_evidence_is_refused_for_the_app_role(engine: Engine) -> None:
    tenant = uuid4()
    with _session(engine, tenant, "cloud") as session:
        mission = _mission(session, tenant, "cloud")
        svc = EvidenceService(
            SqlEvidenceRepository(session, tenant, "cloud"), InMemoryStorageAdapter()
        )
        svc.add(_ctx(tenant, "cloud"), mission, EvidenceInput(EvidenceLabel.REPORTED, "s", "l"))
        session.execute(text("SAVEPOINT p"))
        with pytest.raises(Exception, match="permission denied"):
            session.execute(text("UPDATE platform.evidence_item SET label = 'disputed'"))
