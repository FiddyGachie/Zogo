"""Repositories and ``AuditService`` against PostgreSQL with RLS (task 8.6).

Run against a MIGRATED and SEEDED database. They need ``ZOGO_TEST_ADMIN_DATABASE_URL``, the
migration role URL. Each transaction runs ``SET LOCAL ROLE zogo_platform`` so RLS applies, which
works through a session pooler because the roles are NOLOGIN. Test rows use fresh UUIDs and are
removed after each test. Audit rows are append-only for `zogo_platform`, so the audit tests leave
one small row each in the seed tenants; they are harmless history.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.permissions import Role
from platform_core.repositories import (
    AuditAction,
    AuditRepository,
    AuditService,
    MembershipRecord,
    MembershipRepository,
    TenantMismatchError,
)
from platform_core.repositories import audit as audit_module
from platform_core.request_context import RequestContext
from platform_core.seed import constants
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from tests.integration_support import RlsOnlyMembershipRepository, create_test_engine

pytestmark = pytest.mark.integration

ALPHA, BETA = constants.TENANT_ALPHA_ID, constants.TENANT_BETA_ID
_SET_TENANT = text("SELECT set_config('zogo.tenant_id', :tenant_id, true)")


def _ctx(tenant_id: UUID, subject: str) -> RequestContext:
    return RequestContext(
        subject=subject,
        issuer=constants.LOCAL_ISSUER,
        tenant_id=tenant_id,
        tenant_name="Tenant",
        app_id=None,
        role=Role.OWNER,
        correlation_id=f"corr-{uuid4().hex}",
    )


def _require(variable: str) -> str:
    value = os.environ.get(variable, "").strip()
    if not value:
        pytest.fail(f"{variable} is not set; these integration tests require it", pytrace=False)
    return value


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = _require("ZOGO_TEST_ADMIN_DATABASE_URL")
    eng = create_test_engine(
        normalize_database_url(url, variable="ZOGO_TEST_ADMIN_DATABASE_URL"),
        hide_parameters=True,
    )
    try:
        yield eng
    finally:
        eng.dispose()


def _session(engine: Engine, ctx: RequestContext) -> Session:
    """A session in one transaction: tenant setting first, then ``SET LOCAL ROLE``."""
    session = Session(engine)
    session.begin()
    session.execute(_SET_TENANT, {"tenant_id": str(ctx.tenant_id)})
    session.execute(text("SET LOCAL ROLE zogo_platform"))
    return session


@pytest.fixture
def created_subjects(engine: Engine) -> Iterator[list[str]]:
    subjects: list[str] = []
    yield subjects
    with engine.begin() as conn:
        for tenant_id in (ALPHA, BETA):
            conn.execute(text("SET LOCAL ROLE zogo_platform"))
            conn.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})
            conn.execute(
                text(
                    "DELETE FROM platform.membership "
                    "WHERE tenant_id = :t AND subject = ANY(:subjects)"
                ),
                {"t": tenant_id, "subjects": subjects},
            )
            conn.execute(text("RESET ROLE"))


def _member(tenant_id: UUID, subject: str) -> MembershipRecord:
    return MembershipRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        subject=subject,
        issuer=constants.LOCAL_ISSUER,
        role=Role.VIEWER,
    )


def test_cross_tenant_access_returns_nothing_and_leaves_row_unchanged(
    engine: Engine, created_subjects: list[str]
) -> None:
    subject = f"it-{uuid4().hex}"
    created_subjects.append(subject)
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    with _session(engine, ctx_a) as session:
        row = MembershipRepository(ctx_a, session).add(_member(ALPHA, subject))
        session.commit()
    with _session(engine, ctx_b) as session:
        repo = MembershipRepository(ctx_b, session)
        assert repo.get(row.id) is None
        assert repo.update(row.id, {"role": Role.OWNER}) is None
        assert repo.delete(row.id) is False
        assert all(m.tenant_id == BETA for m in repo.list(limit=200))
        session.rollback()
    with _session(engine, ctx_a) as session:
        assert MembershipRepository(ctx_a, session).get(row.id) == row
        session.rollback()


def test_mismatched_tenant_is_rejected_before_execution(engine: Engine) -> None:
    ctx_a = _ctx(ALPHA, "alice")
    with _session(engine, ctx_a) as session:
        with pytest.raises(TenantMismatchError):
            MembershipRepository(ctx_a, session).add(_member(BETA, f"it-{uuid4().hex}"))
        session.rollback()


def test_rls_alone_hides_and_blocks_cross_tenant_rows(
    engine: Engine, created_subjects: list[str]
) -> None:
    subject = f"it-{uuid4().hex}"
    created_subjects.append(subject)
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    with _session(engine, ctx_a) as session:
        row = MembershipRepository(ctx_a, session).add(_member(ALPHA, subject))
        session.commit()
    with _session(engine, ctx_b) as session:
        unscoped = RlsOnlyMembershipRepository(ctx_b, session)
        assert unscoped.get(row.id) is None
        assert unscoped.delete(row.id) is False
        with pytest.raises(DBAPIError) as caught:
            unscoped.add(_member(ALPHA, f"it-{uuid4().hex}"))
        assert getattr(caught.value.orig, "sqlstate", None) == "42501"
        assert "row-level security" in str(caught.value.orig)
        session.rollback()


def test_audit_row_commits_with_change_and_is_append_only(
    engine: Engine, created_subjects: list[str]
) -> None:
    subject = f"it-{uuid4().hex}"
    created_subjects.append(subject)
    ctx_a, ctx_b = _ctx(ALPHA, "alice"), _ctx(BETA, "bob")
    with _session(engine, ctx_a) as session:
        row = MembershipRepository(ctx_a, session).add(_member(ALPHA, subject))
        event = AuditService(session).record(ctx_a, AuditAction.MEMBERSHIP_CREATED, row.id)
        session.commit()
    assert event.correlation_id == ctx_a.correlation_id
    with _session(engine, ctx_a) as session:
        assert AuditRepository(ctx_a, session).get(event.id) is not None
        with pytest.raises(DBAPIError) as caught:
            session.execute(text("DELETE FROM platform.audit_event WHERE id = :i"), {"i": event.id})
        assert getattr(caught.value.orig, "sqlstate", None) == "42501"
        session.rollback()
    with _session(engine, ctx_b) as session:
        assert AuditRepository(ctx_b, session).get(event.id) is None
        session.rollback()


def test_change_rolls_back_when_audit_insert_fails(
    engine: Engine, created_subjects: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    subject = f"it-{uuid4().hex}"
    created_subjects.append(subject)
    ctx_a = _ctx(ALPHA, "alice")
    existing = uuid4()
    with _session(engine, ctx_a) as session:
        session.execute(
            text(
                "INSERT INTO platform.audit_event (id, tenant_id, actor_subject, action, "
                "target_id, correlation_id, occurred_at) "
                "VALUES (:i, :t, 'alice', 'it.seed.row', 't', 'c', now())"
            ),
            {"i": existing, "t": ALPHA},
        )
        session.commit()

    def fixed_uuid() -> UUID:
        return existing

    monkeypatch.setattr(audit_module, "uuid4", fixed_uuid)
    with _session(engine, ctx_a) as session:
        try:
            row = MembershipRepository(ctx_a, session).add(_member(ALPHA, subject))
            with pytest.raises(IntegrityError):
                AuditService(session).record(ctx_a, AuditAction.MEMBERSHIP_CREATED, row.id)
        finally:
            session.rollback()
    with _session(engine, ctx_a) as session:
        found = session.execute(
            text("SELECT count(*) FROM platform.membership WHERE subject = :s"), {"s": subject}
        ).scalar_one()
        assert found == 0
        session.rollback()
