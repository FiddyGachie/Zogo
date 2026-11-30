"""Tenant repositories, pagination, ``AuditService`` and error mapping (task 8.6).

The repositories run against an in-memory SQLite database with the real SQLAlchemy Core tables
(the ``platform`` schema is an attached database). No PostgreSQL is needed. Row Level Security
is PostgreSQL-only and is covered by ``tests/integration/test_repositories_integration.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.repositories import (
    DEFAULT_PAGE_SIZE,
    AppendOnlyError,
    AppInstallationRecord,
    AppInstallationRepository,
    AuditAction,
    AuditEventRecord,
    AuditRepository,
    AuditService,
    InvalidPageError,
    MembershipRecord,
    MembershipRepository,
    NotFound,
    TenantMismatchError,
    require_found,
)
from platform_core.repositories import audit as audit_module
from platform_core.repositories.tables import metadata
from platform_core.request_context import RequestContext
from platform_core.tenant_resolution import Membership
from sqlalchemy import Delete, Engine, Select, Update, create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings

TENANT_A, TENANT_B = uuid4(), uuid4()


def make_ctx(tenant_id: UUID, subject: str = "alice") -> RequestContext:
    return RequestContext(
        subject=subject,
        issuer="zogo-local",
        tenant_id=tenant_id,
        tenant_name="Tenant",
        app_id=None,
        role=Role.OWNER,
        correlation_id=f"corr-{subject}",
    )


CTX_A, CTX_B = make_ctx(TENANT_A), make_ctx(TENANT_B, "bob")


class UnscopedMembershipRepository(MembershipRepository):
    """Test-only double: no tenant predicate, so only RLS would protect a row (R7.9)."""

    def _scope[S: (Select[Any], Update, Delete)](self, stmt: S) -> S:
        return stmt


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = create_engine("sqlite://", poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _attach(dbapi_connection: Any, _: object) -> None:
        dbapi_connection.execute("ATTACH DATABASE ':memory:' AS platform")

    metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def executed(engine: Engine) -> list[str]:
    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _record(_c: Any, _cur: Any, statement: str, *_rest: Any) -> None:
        statements.append(statement)

    return statements


def member(tenant_id: UUID, subject: str = "s", role: Role = Role.MEMBER) -> MembershipRecord:
    return MembershipRecord(
        id=uuid4(), tenant_id=tenant_id, subject=subject, issuer="zogo-local", role=role
    )


def test_add_sets_tenant_and_get_round_trips(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        created = repo.add(member(TENANT_A, "carol", Role.ADMIN))
        assert created.tenant_id == TENANT_A
        assert repo.get(created.id) == created
        assert created.role is Role.ADMIN


def test_cross_tenant_and_missing_are_indistinguishable(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        row = MembershipRepository(CTX_A, session).add(member(TENANT_A))
        other = MembershipRepository(CTX_B, session)
        assert other.get(row.id) is None
        assert other.get(uuid4()) is None
        assert other.update(row.id, {"subject": "x"}) is None
        assert other.update(uuid4(), {"subject": "x"}) is None
        assert other.delete(row.id) is False
        assert other.delete(uuid4()) is False
        assert other.list() == []
        assert MembershipRepository(CTX_A, session).get(row.id) == row


def test_every_select_update_delete_carries_the_tenant_predicate(
    engine: Engine, executed: list[str]
) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        row = repo.add(member(TENANT_A))
        executed.clear()
        repo.get(row.id)
        repo.list()
        repo.update(row.id, {"subject": "z"})
        repo.delete(row.id)
    assert len(executed) == 4
    for statement in executed:
        assert "tenant_id = ?" in statement


def test_unscoped_double_removes_the_predicate(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        row = MembershipRepository(CTX_A, session).add(member(TENANT_A))
        assert UnscopedMembershipRepository(CTX_B, session).get(row.id) == row


def test_add_with_other_tenant_raises_before_any_statement(
    engine: Engine, executed: list[str]
) -> None:
    with Session(engine) as session, session.begin():
        executed.clear()
        with pytest.raises(TenantMismatchError):
            MembershipRepository(CTX_A, session).add(member(TENANT_B))
        assert executed == []


def test_update_with_other_tenant_raises_before_any_statement(
    engine: Engine, executed: list[str]
) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        row = repo.add(member(TENANT_A))
        executed.clear()
        with pytest.raises(TenantMismatchError):
            repo.update(row.id, {"tenant_id": TENANT_B})
        assert executed == []
        assert repo.update(row.id, {"tenant_id": TENANT_A, "subject": "ok"}) is not None


def test_update_rejects_id_and_unknown_columns(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        row = repo.add(member(TENANT_A))
        with pytest.raises(ValueError, match="id cannot"):
            repo.update(row.id, {"id": uuid4()})
        with pytest.raises(ValueError, match="unknown column"):
            repo.update(row.id, {"nope": 1})
        assert repo.update(row.id, {}) == row


def test_update_converts_role_enum(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        row = repo.add(member(TENANT_A))
        changed = repo.update(row.id, {"role": Role.VIEWER})
        assert changed is not None
        assert changed.role is Role.VIEWER


def test_list_default_page_size_and_limits(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        repo = MembershipRepository(CTX_A, session)
        for index in range(DEFAULT_PAGE_SIZE + 10):
            repo.add(member(TENANT_A, f"s{index}"))
        MembershipRepository(CTX_B, session).add(member(TENANT_B, "other"))
        assert len(repo.list()) == 50
        assert len(repo.list(limit=200)) == 60
        assert len(repo.list(limit=10, offset=55)) == 5
        assert all(m.tenant_id == TENANT_A for m in repo.list(limit=200))
        for bad_limit in (0, -1, 201, True):
            with pytest.raises(InvalidPageError) as caught:
                repo.list(limit=bad_limit)
            assert caught.value.field == "limit"
        with pytest.raises(InvalidPageError) as caught:
            repo.list(offset=-1)
        assert caught.value.field == "offset"


def test_app_installation_repository(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        repo = AppInstallationRepository(CTX_A, session)
        repo.add(AppInstallationRecord(id=uuid4(), tenant_id=TENANT_A, app_id="home"))
        repo.add(AppInstallationRecord(id=uuid4(), tenant_id=TENANT_A, app_id="cloud"))
        assert [r.app_id for r in repo.list()] == ["cloud", "home"]
        assert AppInstallationRepository(CTX_B, session).list() == []


def test_require_found_raises_not_found() -> None:
    with pytest.raises(NotFound):
        require_found(None)
    row = member(TENANT_A)
    assert require_found(row) is row


# --- AuditService -------------------------------------------------------------------------


def test_audit_record_writes_all_fields(engine: Engine) -> None:
    stamp = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    target = uuid4()
    with Session(engine) as session, session.begin():
        event_row = AuditService(session, clock=lambda: stamp).record(
            CTX_A, AuditAction.MEMBERSHIP_CREATED, target
        )
        assert event_row.tenant_id == TENANT_A
        assert event_row.actor_subject == "alice"
        assert event_row.action == "membership.created"
        assert event_row.target_id == str(target)
        assert event_row.correlation_id == "corr-alice"
        assert event_row.occurred_at.replace(tzinfo=UTC) == stamp
        assert AuditRepository(CTX_A, session).list() == [event_row]
        assert AuditRepository(CTX_B, session).list() == []
        assert AuditRepository(CTX_B, session).get(event_row.id) is None


@pytest.mark.parametrize(
    ("action", "target"),
    [("", "t"), ("Bad Action", "t"), ("x", "t"), ("membership.created", ""), ("a.b.c", "x" * 257)],
)
def test_audit_record_rejects_bad_input(engine: Engine, action: str, target: str) -> None:
    with Session(engine) as session, session.begin(), pytest.raises(ValueError):  # noqa: PT011
        AuditService(session).record(CTX_A, action, target)


def _fixed(value: datetime) -> Callable[[], datetime]:
    def clock() -> datetime:
        return value

    return clock


def test_audit_record_rejects_non_utc_clock(engine: Engine) -> None:
    for naive in (datetime(2026, 1, 1), datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=2)))):
        with Session(engine) as session, session.begin(), pytest.raises(ValueError):  # noqa: PT011
            AuditService(session, clock=_fixed(naive)).record(CTX_A, "a.b.c", "t")


def test_audit_repository_is_append_only(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        row = AuditService(session).record(CTX_A, AuditAction.APP_INSTALLED, "cloud")
        repo = AuditRepository(CTX_A, session)
        with pytest.raises(AppendOnlyError):
            repo.update(row.id, {"action": "x.y.z"})
        with pytest.raises(AppendOnlyError):
            repo.delete(row.id)
        with pytest.raises(TenantMismatchError):
            repo.add(
                AuditEventRecord(
                    id=uuid4(),
                    tenant_id=TENANT_B,
                    actor_subject="a",
                    action="a.b.c",
                    target_id="t",
                    correlation_id="c",
                    occurred_at=datetime.now(UTC),
                )
            )


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM platform.{table}")).scalar_one())  # noqa: S608


def test_audit_and_change_commit_together(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        row = MembershipRepository(CTX_A, session).add(member(TENANT_A))
        AuditService(session).record(CTX_A, AuditAction.MEMBERSHIP_CREATED, row.id)
    assert (_count(engine, "membership"), _count(engine, "audit_event")) == (1, 1)


def test_change_rolls_back_when_audit_insert_fails(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(engine) as session, session.begin():
        AuditService(session).record(CTX_A, AuditAction.APP_INSTALLED, "cloud")
    with engine.begin() as conn:
        existing = conn.execute(text("SELECT id FROM platform.audit_event")).scalar_one()
    duplicate = UUID(str(existing)) if not isinstance(existing, UUID) else existing
    monkeypatch.setattr(audit_module, "uuid4", lambda: duplicate)

    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        row = MembershipRepository(CTX_A, session).add(member(TENANT_A))
        AuditService(session).record(CTX_A, AuditAction.MEMBERSHIP_CREATED, row.id)
    assert _count(engine, "membership") == 0
    assert _count(engine, "audit_event") == 1


# --- error mapping ------------------------------------------------------------------------


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:  # noqa: S107
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        return []

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return []


def _client() -> TestClient:
    app = create_app(
        load_settings(
            {
                "ZOGO_ENV": "test",
                "ZOGO_AUTH_MODE": "local_test",
                "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
            }
        ),
        auth_adapter=_Auth(),
        directory=_Directory(),
    )

    def boom(kind: str) -> None:
        if kind == "missing":
            raise NotFound
        if kind == "mismatch":
            raise TenantMismatchError
        raise InvalidPageError("limit")

    app.add_api_route(f"{API_PREFIX}/boom/{{kind}}", boom)
    return TestClient(app)


def _shape(response: Any) -> tuple[int, str, str, list[Any]]:
    error = response.json()["error"]
    return response.status_code, error["code"], error["message"], error["details"]


def test_not_found_matches_unknown_route_exactly() -> None:
    client = _client()
    assert _shape(client.get(f"{API_PREFIX}/boom/missing")) == _shape(
        client.get(f"{API_PREFIX}/no-such-route")
    )
    assert _shape(client.get(f"{API_PREFIX}/boom/missing"))[:2] == (404, "not_found")


def test_tenant_mismatch_maps_to_403_forbidden() -> None:
    status, code, message, _ = _shape(_client().get(f"{API_PREFIX}/boom/mismatch"))
    assert (status, code, message) == (403, "forbidden", "Forbidden")


def test_invalid_page_maps_to_422_validation_error() -> None:
    status, code, _, details = _shape(_client().get(f"{API_PREFIX}/boom/page"))
    assert (status, code) == (422, "validation_error")
    assert details == [{"loc": ["query", "limit"], "msg": "Invalid page parameter"}]
