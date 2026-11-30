"""Database tests for ``FencedTx`` (task 7.10). The USER runs them; they were not run by the author.

Uses ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role), which may be the Supabase session
pooler. Every FencedTx transaction uses ``set_config(..., true)`` and ``SET LOCAL`` only, and the
tool body switches to ``SET LOCAL ROLE zogo_app_cloud`` so the pre-commit checks and the tool
write run under the application role and its RLS policies. Nothing is set at session level.

The tests commit rows (a throwaway schema, one tenant, mission and dispatch row) because
``FencedTx`` opens its own connection. A random tenant is used and everything is removed with the
migration role in teardown. Run against a disposable or test database only.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from mission_core.domain.models import ScopeViolationError, StaleLeaseError
from mission_core.services.fenced_tx import FencedTx
from platform_core.db.engine import normalize_database_url
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration_support import create_test_engine, new_demo_tenant

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
APP = "cloud"
ROLE = "zogo_app_cloud"
SCHEMA = "zogo_fence_test"


@dataclass(frozen=True)
class _Claim:
    dispatch_id: str
    lease_epoch: int
    lease_owner: str


@dataclass(frozen=True)
class _Rig:
    engine: Engine
    tenant: UUID
    dispatch_id: UUID
    claim: _Claim


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    eng = create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)
    with eng.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        conn.execute(text(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.tool_row (id uuid, note text)"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {ROLE}"))
        conn.execute(text(f"GRANT SELECT, INSERT ON {SCHEMA}.tool_row TO {ROLE}"))
    try:
        yield eng
    finally:
        with eng.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        eng.dispose()


@pytest.fixture
def rig(engine: Engine) -> Iterator[_Rig]:
    tenant = new_demo_tenant(engine)
    mission, dispatch = uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, "
                "objective, state, state_reason, actor_issuer, actor_subject, correlation_id, "
                "idempotency_key, request_hash, deadline_at) VALUES (:m, :t, :a, "
                "'reference_noop', 'objective', 'queued', 'none', 'iss', 'sub', 'corr', "
                ":key, 'hash', now() + interval '1 day')"
            ),
            {"m": mission, "t": tenant, "a": APP, "key": f"k-{uuid4().hex}"},
        )
        conn.execute(
            text(
                "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, "
                "app_id, lease_owner, lease_epoch) VALUES (:d, :m, :t, :a, 'w-1', 5)"
            ),
            {"d": dispatch, "m": mission, "t": tenant, "a": APP},
        )
    try:
        yield _Rig(engine, tenant, dispatch, _Claim(str(dispatch), 5, "w-1"))
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {SCHEMA}.tool_row"))  # noqa: S608 (constant name)
            conn.execute(
                text("DELETE FROM platform.mission_dispatch WHERE dispatch_id = :d"),
                {"d": dispatch},
            )
            conn.execute(text("DELETE FROM platform.mission WHERE mission_id = :m"), {"m": mission})


def _fenced(rig: _Rig) -> FencedTx:
    return FencedTx(rig.engine, rig.tenant, APP, rig.claim, SCHEMA)


def _write_row(session_execute: object, note: str) -> None:
    session_execute(  # type: ignore[operator]
        text("INSERT INTO tool_row (id, note) VALUES (:i, :n)"), {"i": uuid4(), "n": note}
    )


def _count(engine: Engine) -> int:
    with engine.connect() as conn:
        query = text(f"SELECT count(*) FROM {SCHEMA}.tool_row")  # noqa: S608 (constant name)
        value = conn.execute(query).scalar_one()
        conn.rollback()
    return int(value)


def _reclaim(engine: Engine, dispatch_id: UUID) -> None:
    """Simulate ``claim_dispatch`` by another worker (a committed NO KEY UPDATE)."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE platform.mission_dispatch SET lease_owner = 'w-2', "
                "lease_epoch = lease_epoch + 1 WHERE dispatch_id = :d"
            ),
            {"d": dispatch_id},
        )


def test_committed_tool_row_unqualified_in_declared_schema(rig: _Rig) -> None:
    with _fenced(rig).begin() as session:
        session.execute(text(f"SET LOCAL ROLE {ROLE}"))
        _write_row(session.execute, "ok")  # unqualified: resolved through the local search_path
    assert _count(rig.engine) == 1


def _reclaim_with_lock_timeout(
    engine: Engine, dispatch_id: UUID, timeout_ms: int, outcome: list[BaseException | None]
) -> None:
    """``_reclaim`` under ``SET LOCAL lock_timeout``; stores the error, or None on commit."""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("SELECT set_config('lock_timeout', :ms, true)"), {"ms": f"{timeout_ms}ms"}
            )
            conn.execute(
                text(
                    "UPDATE platform.mission_dispatch SET lease_owner = 'w-2', "
                    "lease_epoch = lease_epoch + 1 WHERE dispatch_id = :d"
                ),
                {"d": dispatch_id},
            )
        outcome.append(None)
    except BaseException as exc:  # noqa: BLE001 (handed to the asserting thread)
        outcome.append(exc)


def _stored_epoch(engine: Engine, dispatch_id: UUID) -> int:
    with engine.connect() as conn:
        value = conn.execute(
            text("SELECT lease_epoch FROM platform.mission_dispatch WHERE dispatch_id = :d"),
            {"d": dispatch_id},
        ).scalar_one()
        conn.rollback()
    return int(value)


def test_stale_epoch_after_reclaim_blocks_commit(rig: _Rig) -> None:
    """FencedTx holds FOR SHARE (R27.5), so a reclaim waits for it instead of racing the commit.

    1. While the fenced transaction is open, a reclaim with a short lock_timeout is refused with
       55P03 after waiting, and the lease stays at epoch 5, so the fenced commit succeeds.
    2. A reclaim with a long lock_timeout stays blocked while the fenced transaction is open and
       commits only after it ended. The old claim is then stale: it cannot open a transaction.
    """

    # 1. the wait is bounded by the lock timeout; nothing changed, so the commit goes through
    refused: list[BaseException | None] = []
    with _fenced(rig).begin() as session:
        session.execute(text(f"SET LOCAL ROLE {ROLE}"))
        _write_row(session.execute, "first")
        started = time.monotonic()
        short = threading.Thread(
            target=_reclaim_with_lock_timeout,
            args=(rig.engine, rig.dispatch_id, 750, refused),
            daemon=True,  # a stuck thread must never keep the test process alive
        )
        short.start()
        short.join(timeout=15)
        waited = time.monotonic() - started
        assert not short.is_alive()
    error = refused[0]
    assert isinstance(error, DBAPIError)
    assert getattr(error.orig, "sqlstate", None) == "55P03"  # lock_not_available
    assert waited >= 0.5  # it waited on the FOR SHARE lock, it did not fail at once
    assert _stored_epoch(rig.engine, rig.dispatch_id) == 5
    assert _count(rig.engine) == 1

    # 2. a reclaim without a short timeout waits for the end of the fenced transaction
    reclaimed: list[BaseException | None] = []
    # Bounded: the reclaim's lock wait (10 s) is shorter than the final join, and the fenced
    # transaction is released by the ``with`` block even when an assertion inside it fails.
    long = threading.Thread(
        target=_reclaim_with_lock_timeout,
        args=(rig.engine, rig.dispatch_id, 10000, reclaimed),
        daemon=True,
    )
    try:
        with _fenced(rig).begin() as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            _write_row(session.execute, "second")
            long.start()
            long.join(timeout=1.0)
            assert long.is_alive()  # blocked behind the fenced transaction
            assert _stored_epoch(rig.engine, rig.dispatch_id) == 5
    finally:
        if long.ident is not None:
            long.join(timeout=20)
    assert not long.is_alive()
    assert reclaimed == [None]
    assert _stored_epoch(rig.engine, rig.dispatch_id) == 6
    assert _count(rig.engine) == 2  # the fenced transaction committed before the reclaim

    # the stale epoch now blocks a new fenced transaction from running or committing anything
    ran = False
    with pytest.raises(StaleLeaseError):
        with _fenced(rig).begin() as session:
            ran = True
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            _write_row(session.execute, "must not persist")
    assert not ran
    assert _count(rig.engine) == 2


def test_stale_epoch_before_open_never_runs_body(rig: _Rig) -> None:
    _reclaim(rig.engine, rig.dispatch_id)
    ran = False
    with pytest.raises(StaleLeaseError):
        with _fenced(rig).begin():
            ran = True
    assert not ran


def test_changed_tenant_setting_rolls_back(rig: _Rig) -> None:
    with pytest.raises(ScopeViolationError):
        with _fenced(rig).begin() as session:
            session.execute(text(f"SET LOCAL ROLE {ROLE}"))
            _write_row(session.execute, "must not persist")
            session.execute(
                text("SELECT set_config('zogo.tenant_id', :t, true)"), {"t": str(uuid4())}
            )
    assert _count(rig.engine) == 0


def test_settings_do_not_leak_to_the_pooled_connection(rig: _Rig) -> None:
    """Transaction-local settings are gone after commit, so a pooler cannot carry them over."""
    with _fenced(rig).begin():
        pass
    with rig.engine.connect() as conn:
        tenant = conn.execute(text("SELECT current_setting('zogo.tenant_id', true)")).scalar()
        path = conn.execute(text("SHOW search_path")).scalar()
        conn.rollback()
    assert tenant in (None, "")
    assert SCHEMA not in str(path)
