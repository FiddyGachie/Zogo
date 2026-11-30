"""Database tests for ``MissionService.create`` and ``SqlCreateTx`` (task 5.2). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role, possibly the session pooler).
Seed-free: creation transactions run through ``scoped_transaction`` and then
``SET LOCAL ROLE zogo_app_cloud``, so RLS and the column grants apply. Counting runs as the
migration role inside a tenant- and app-scoped transaction. Nothing is set at session level.
Membership is stubbed, because whether the app role may execute
``platform.memberships_for_subject`` is a deployment question these tests do not answer.

Rows are committed under a random tenant (the concurrency test needs real commits).
``mission_event`` and ``audit_event`` are append-only by trigger, so those rows stay behind. Use a
disposable or test database.
"""

# ruff: noqa: S608
from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from uuid import UUID, uuid4

import pytest
from mission_core.domain.identity import IdentityKey
from mission_core.repositories.create_tx import SqlCreateTx
from mission_core.services.create_ports import (
    CreateActor,
    CreateCommand,
    CreateError,
    CreateResult,
    CreateTx,
    NewTask,
)
from mission_core.services.mission_service import MissionService
from mission_core.services.required_rules import MissionTypeRuleRegistry
from mission_core.services.verification_engine import RuleSpec
from platform_core.db.engine import normalize_database_url
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text

from tests.integration_support import create_test_engine, ensure_demo_tenants

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
ACTOR = CreateActor(IdentityKey("iss", "sub"), "corr-create-1")
REGISTRY = MissionTypeRuleRegistry(
    {(APP, "assessment"): [RuleSpec("r1", True, "v", "ok"), RuleSpec("r2", False, "w", "ok")]}
)
_TABLES = (
    "mission",
    "mission_task",
    "mission_task_dependency",
    "mission_required_rule",
    "mission_idempotency",
    "mission_dispatch",
    "mission_event",
    "audit_event",
)


class _Tx(SqlCreateTx):
    def membership_role(self, issuer: str, subject: str) -> str | None:
        return "member"


class _FailingAuditTx(_Tx):
    """Fails on the last write, after every other row of the creation exists."""

    def record_audit(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("audit insert failed")


def _opener(
    engine: Engine, tenant: UUID, tx_class: type[_Tx] = _Tx
) -> Callable[[], AbstractContextManager[CreateTx]]:
    @contextmanager
    def opener() -> Iterator[CreateTx]:
        with scoped_transaction(engine, tenant, APP) as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            yield tx_class(session, tenant, APP)

    return opener


def _create(
    engine: Engine,
    tenant: UUID,
    key: str = "idem-key-1",
    request_hash: str = "hash",
    tx_class: type[_Tx] = _Tx,
    tasks: tuple[NewTask, ...] = (),
) -> CreateResult:
    return MissionService().create(
        _opener(engine, tenant, tx_class),
        ACTOR,
        CreateCommand(
            mission_id=uuid4(),
            app_id=APP,
            mission_type="assessment",
            objective="check the fleet",
            request_hash=request_hash,
            idempotency_key=key,
            deadline_seconds=3600,
            tasks=tasks,
        ),
        rule_registry=REGISTRY,
    )


def _counts(engine: Engine, tenant: UUID) -> dict[str, int]:
    with scoped_transaction(engine, tenant, APP) as session:
        return {
            table: int(
                session.execute(
                    text(
                        f"SELECT count(*) FROM platform.{table} "
                        "WHERE tenant_id = CAST(:t AS uuid) AND app_id = :a"
                    ),
                    {"t": str(tenant), "a": APP},
                ).scalar_one()
            )
            for table in _TABLES
        }


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True, pool_size=12
    )
    try:
        yield eng
    finally:
        eng.dispose()


def _new_tenant(engine: Engine) -> UUID:
    """A random tenant with a platform.tenant row (audit_event has a foreign key to it)."""
    tenant = uuid4()
    ensure_demo_tenants(engine, tenant)
    return tenant


def test_one_create_writes_exactly_one_row_set(engine: Engine) -> None:
    tenant = _new_tenant(engine)
    result = _create(
        engine,
        tenant,
        tasks=(NewTask("a", "t", "1"), NewTask("b", "t", "1", depends_on=("a",))),
    )
    assert not result.replay and result.mission.state.value == "queued"
    assert _counts(engine, tenant) == {
        "mission": 1,
        "mission_task": 2,
        "mission_task_dependency": 1,
        "mission_required_rule": 2,
        "mission_idempotency": 1,
        "mission_dispatch": 1,
        "mission_event": 1,
        "audit_event": 1,
    }


def test_replay_returns_the_mission_and_adds_no_rows(engine: Engine) -> None:
    tenant = _new_tenant(engine)
    first = _create(engine, tenant)
    before = _counts(engine, tenant)
    second = _create(engine, tenant)
    assert second.replay and second.mission.mission_id == first.mission.mission_id
    assert _counts(engine, tenant) == before


def test_conflicting_request_hash_is_refused_and_adds_no_rows(engine: Engine) -> None:
    tenant = _new_tenant(engine)
    _create(engine, tenant, request_hash="hash-a")
    before = _counts(engine, tenant)
    with pytest.raises(CreateError) as err:
        _create(engine, tenant, request_hash="hash-b")
    assert err.value.code == "idempotency_key_conflict"
    assert _counts(engine, tenant) == before


def test_same_key_in_another_tenant_is_a_separate_mission(engine: Engine) -> None:
    one, other = _new_tenant(engine), _new_tenant(engine)
    assert _create(engine, one).mission.mission_id != _create(engine, other).mission.mission_id


def test_concurrent_duplicate_creates_produce_one_mission(engine: Engine) -> None:
    tenant = _new_tenant(engine)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(
            pool.map(lambda _: _create(engine, tenant, key="idem-race-1"), range(10), timeout=120)
        )
    assert len({r.mission.mission_id for r in results}) == 1
    assert sum(1 for r in results if not r.replay) == 1
    counts = _counts(engine, tenant)
    assert counts["mission"] == counts["mission_dispatch"] == counts["mission_event"] == 1
    assert counts["mission_idempotency"] == counts["audit_event"] == 1
    assert counts["mission_required_rule"] == 2


def test_failing_insert_rolls_back_every_row(engine: Engine) -> None:
    tenant = _new_tenant(engine)
    with pytest.raises(RuntimeError, match="audit insert failed"):
        _create(
            engine,
            tenant,
            tx_class=_FailingAuditTx,
            tasks=(NewTask("a", "t", "1"),),
        )
    assert set(_counts(engine, tenant).values()) == {0}
