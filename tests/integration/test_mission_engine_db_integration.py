"""Database tests for revision ``mission_engine_0001`` (tasks 1.4 and 1.5). The USER runs them.

Connection: ``ZOGO_TEST_ADMIN_DATABASE_URL`` (the migration role) and ``ZOGO_TEST_DATABASE_URL``
(the shared guard in tests/conftest.py). Both may point at the Supabase session pooler: every
test runs inside one transaction, uses ``SET LOCAL ROLE`` to a NOLOGIN role and
``set_config(..., true)`` for the tenant and app, and rolls back. Nothing is set at session
level. Two tests need committed rows (SKIP LOCKED needs a second connection); they use a random
tenant and app and delete their rows with the migration role afterwards.

The round trip downgrades to ``platform_0002`` and upgrades again, so it needs
``ZOGO_ALLOW_DESTRUCTIVE_TESTS=1`` and refuses to run when ``platform.tenant`` holds a non-demo
tenant. The database must be migrated to head and seeded (the integration conftest does that).
"""

from __future__ import annotations

# tenant-unseeded: rolled back or cleaned up; the audit_event test uses a seeded tenant
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.seed import constants
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration_support import alembic_must_succeed, create_test_engine, migrate_and_seed

pytestmark = pytest.mark.integration

ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
INSUFFICIENT_PRIVILEGE = "42501"
RESTRICT_VIOLATION = "23001"
CHECK_VIOLATION = "23514"
RAISE_EXCEPTION = "P0001"

APP_ROLES = ("zogo_app_cloud", "zogo_app_home")
_ROLE_ALLOWLIST = {*APP_ROLES, "zogo_dispatcher", "zogo_platform"}
MISSION_TABLES = (
    "mission",
    "mission_task",
    "mission_task_dependency",
    "mission_event",
    "mission_dispatch",
    "mission_required_rule",
    "policy_rule",
    "mission_idempotency",
    "policy_decision",
    "approval",
    "action_intent",
    "action_receipt",
    "evidence_item",
    "verification_check",
)
HASH = "a" * 64

# One INSERT per table. Bind names: t tenant, a app, m mission, i row id.
_SEED: dict[str, str] = {
    "mission": (
        "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
        "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
        "request_hash, deadline_at) VALUES (:m, :t, :a, 'reference_noop', 'objective', "
        "'queued', 'none', 'iss', 'sub', 'corr', :key, 'hash', now() + interval '1 day')"
    ),
    "mission_task": (
        "INSERT INTO platform.mission_task (task_id, mission_id, tenant_id, app_id, name, "
        "tool_name, tool_version, status, correlation_id) "
        "VALUES (:i, :m, :t, :a, 'task', 'tool', '1', 'pending', 'corr')"
    ),
    "mission_task_dependency": (
        "INSERT INTO platform.mission_task_dependency (tenant_id, app_id, mission_id, task_id, "
        "depends_on_task_id) VALUES (:t, :a, :m, :i, :i2)"
    ),
    "mission_event": (
        "INSERT INTO platform.mission_event (event_id, mission_id, tenant_id, app_id, sequence, "
        "event_type, payload, correlation_id, actor_issuer, actor, actor_kind) "
        "VALUES (:i, :m, :t, :a, 1, 'mission_created', '{}'::json, 'corr', 'iss', 'sub', 'user')"
    ),
    "mission_dispatch": (
        "INSERT INTO platform.mission_dispatch (dispatch_id, mission_id, tenant_id, app_id) "
        "VALUES (:i, :m, :t, :a)"
    ),
    "mission_required_rule": (
        "INSERT INTO platform.mission_required_rule (mission_id, tenant_id, app_id, rule_id, "
        "required, verifier, expected) VALUES (:m, :t, :a, 'rule-1', true, 'v', '{}'::json)"
    ),
    "policy_rule": (
        "INSERT INTO platform.policy_rule (rule_id, tenant_id, app_id, approval_ttl_seconds, "
        "definition) VALUES (:i, :t, :a, 300, '{}'::json)"
    ),
    "mission_idempotency": (
        "INSERT INTO platform.mission_idempotency (tenant_id, app_id, idempotency_key, "
        "request_hash, mission_id) VALUES (:t, :a, :key, 'hash', :m)"
    ),
    "policy_decision": (
        "INSERT INTO platform.policy_decision (decision_id, tenant_id, app_id, mission_id, "
        "action_context, decision, reason_code, policy_version) "
        "VALUES (:i, :t, :a, :m, '{}'::json, 'allow', 'ok', '1')"
    ),
    "approval": (
        "INSERT INTO platform.approval (approval_id, tenant_id, app_id, mission_id, action_hash, "
        "action_summary, requester_issuer, requester_subject, status, expires_at) "
        "VALUES (:i, :t, :a, :m, :hash, '{}'::json, 'iss', 'sub', 'pending', "
        "now() + interval '1 hour')"
    ),
    "action_intent": (
        "INSERT INTO platform.action_intent (intent_id, tenant_id, app_id, mission_id, "
        "idempotency_key, action_hash, target, status) "
        "VALUES (:i, :t, :a, :m, :key, :hash, 'target', 'intended')"
    ),
    "action_receipt": (
        "INSERT INTO platform.action_receipt (receipt_id, tenant_id, app_id, intent_id, "
        "provider_receipt_id, responded_at) VALUES (:i, :t, :a, :i2, 'r', now())"
    ),
    "evidence_item": (
        "INSERT INTO platform.evidence_item (evidence_id, tenant_id, app_id, mission_id, label, "
        "provenance) VALUES (:i, :t, :a, :m, 'observed', '{}'::json)"
    ),
    "verification_check": (
        "INSERT INTO platform.verification_check (check_id, tenant_id, app_id, mission_id, "
        "rule_id, required, result) VALUES (:i, :t, :a, :m, 'rule-1', true, 'passed')"
    ),
}


def _admin_engine_or_fail() -> Engine:
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    return create_test_engine(normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    eng = _admin_engine_or_fail()
    try:
        with eng.connect() as conn:
            present = conn.execute(text("SELECT to_regclass('platform.mission_dispatch')")).scalar()
            conn.rollback()
        if present is None:
            pytest.fail(
                "platform.mission_dispatch is missing: run `uv run alembic upgrade head` first",
                pytrace=False,
            )
        yield eng
    finally:
        eng.dispose()


@contextmanager
def _tx(engine: Engine) -> Iterator[Connection]:
    """One transaction that is always rolled back."""
    conn = engine.connect()
    trans = conn.begin()
    try:
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _scope(conn: Connection, tenant: UUID | None, app: str | None) -> None:
    conn.execute(
        text("SELECT set_config('zogo.tenant_id', :t, true), set_config('zogo.app_id', :a, true)"),
        {"t": "" if tenant is None else str(tenant), "a": app or ""},
    )


def _as(conn: Connection, role: str) -> None:
    assert role in _ROLE_ALLOWLIST
    conn.exec_driver_sql(f"SET LOCAL ROLE {role}")


def _reset(conn: Connection) -> None:
    conn.exec_driver_sql("RESET ROLE")


def _attempt(conn: Connection, sql: str, params: dict[str, Any] | None = None) -> str | None:
    """Run ``sql`` in a savepoint. Return the SQLSTATE of the failure, or None on success."""
    conn.exec_driver_sql("SAVEPOINT attempt")
    try:
        conn.execute(text(sql), params or {})
    except DBAPIError as exc:
        conn.exec_driver_sql("ROLLBACK TO SAVEPOINT attempt")
        return str(getattr(exc.orig, "sqlstate", None))
    conn.exec_driver_sql("RELEASE SAVEPOINT attempt")
    return None


def _params(tenant: UUID, app: str, mission: UUID, **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "t": tenant,
        "a": app,
        "m": mission,
        "i": uuid4(),
        "i2": uuid4(),
        "key": f"key-{uuid4().hex}",
        "hash": HASH,
    }
    base.update(extra)
    return base


def _insert(conn: Connection, table: str, params: dict[str, Any]) -> str | None:
    """Insert one seed row as the current role."""
    return _attempt(conn, _SEED[table], params)


def _seed_mission(conn: Connection, tenant: UUID, app: str, role: str = "zogo_app_cloud") -> UUID:
    mission = uuid4()
    _scope(conn, tenant, app)
    _as(conn, role)
    state = _attempt(conn, _SEED["mission"], _params(tenant, app, mission))
    assert state is None, f"mission seed failed with SQLSTATE {state}"
    return mission


def _bump(conn: Connection, mission: UUID, state: str, version: int) -> str | None:
    return _attempt(
        conn,
        "UPDATE platform.mission SET state = :s, version = :v WHERE mission_id = :m",
        {"s": state, "v": version, "m": mission},
    )


# ----------------------------------------------------------------------------- triggers


def test_version_bump_requires_old_plus_one(engine: Engine) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        assert _bump(conn, mission, "planning", 1) == CHECK_VIOLATION  # not old + 1
        assert _bump(conn, mission, "planning", 3) == CHECK_VIOLATION
        assert _bump(conn, mission, "planning", 2) is None
        version = conn.execute(
            text("SELECT version FROM platform.mission WHERE mission_id = :m"), {"m": mission}
        ).scalar_one()
        assert version == 2


def test_terminal_state_is_final(engine: Engine) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        assert _bump(conn, mission, "cancelled", 2) is None
        assert _bump(conn, mission, "running", 3) == RESTRICT_VIOLATION
        state = conn.execute(
            text("SELECT state FROM platform.mission WHERE mission_id = :m"), {"m": mission}
        ).scalar_one()
        assert state == "cancelled"


def test_succeeded_requires_a_snapshot_and_passed_required_checks(engine: Engine) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        empty = _seed_mission(conn, tenant, "cloud")
        assert _bump(conn, empty, "succeeded", 2) == RAISE_EXCEPTION  # empty rule snapshot

        unmet = _seed_mission(conn, tenant, "cloud")
        assert _insert(conn, "mission_required_rule", _params(tenant, "cloud", unmet)) is None
        assert _bump(conn, unmet, "succeeded", 2) == RAISE_EXCEPTION  # no passed check

        failed = _seed_mission(conn, tenant, "cloud")
        assert _insert(conn, "mission_required_rule", _params(tenant, "cloud", failed)) is None
        sql = _SEED["verification_check"].replace("'passed'", "'failed'")
        assert _attempt(conn, sql, _params(tenant, "cloud", failed)) is None
        assert _bump(conn, failed, "succeeded", 2) == RAISE_EXCEPTION  # failed is not passed

        met = _seed_mission(conn, tenant, "cloud")
        assert _insert(conn, "mission_required_rule", _params(tenant, "cloud", met)) is None
        assert _insert(conn, "verification_check", _params(tenant, "cloud", met)) is None
        assert _bump(conn, met, "succeeded", 2) is None


def test_approval_hash_and_summary_are_immutable(engine: Engine) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        params = _params(tenant, "cloud", mission)
        assert _attempt(conn, _SEED["approval"], params) is None
        update = "UPDATE platform.approval SET {} WHERE approval_id = :i"
        assert (
            _attempt(conn, update.format("action_hash = :other"), {**params, "other": "b" * 64})
            == RAISE_EXCEPTION
        )
        assert (
            _attempt(conn, update.format("action_summary = '[]'::json"), params) == RAISE_EXCEPTION
        )
        assert _attempt(conn, update.format("status = 'approved'"), params) is None


def _seed_event_rows(conn: Connection, tenant: UUID) -> UUID:
    mission = _seed_mission(conn, tenant, "cloud")
    assert _attempt(conn, _SEED["mission_event"], _params(tenant, "cloud", mission)) is None
    audit = (
        "INSERT INTO platform.audit_event (id, tenant_id, actor_subject, action, target_id, "
        "correlation_id, app_id, mission_id) "
        "VALUES (:i, :t, 'sub', 'mission.created', 'x', 'corr', 'cloud', :m)"
    )
    assert _attempt(conn, audit, _params(tenant, "cloud", mission)) is None
    return mission


def _write_statements(table: str) -> tuple[str, str, str]:
    assert table in {"mission_event", "audit_event"}
    return (
        f"UPDATE platform.{table} SET correlation_id = 'x'",  # noqa: S608
        f"DELETE FROM platform.{table}",  # noqa: S608
        f"TRUNCATE platform.{table}",
    )


@pytest.mark.parametrize("table", ["mission_event", "audit_event"])
def test_event_tables_are_append_only_for_every_role(engine: Engine, table: str) -> None:
    tenant = constants.TENANT_ALPHA_ID  # audit_event.tenant_id has a foreign key to tenant
    with _tx(engine) as conn:
        _seed_event_rows(conn, tenant)
        for role in APP_ROLES:
            _scope(conn, tenant, "cloud")
            _as(conn, role)
            for statement in _write_statements(table):
                assert _attempt(conn, statement) == INSUFFICIENT_PRIVILEGE, (role, statement)
            _reset(conn)
        # The migration role owns the table, so only the triggers stop it.
        _scope(conn, tenant, "cloud")
        for statement in _write_statements(table):
            assert _attempt(conn, statement) == RESTRICT_VIOLATION, statement


def test_actor_kind_check_and_evidence_and_policy_rule_grants(engine: Engine) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        bad = _SEED["mission_event"].replace("'user')", "'robot')")
        assert _attempt(conn, bad, _params(tenant, "cloud", mission)) == CHECK_VIOLATION
        ok = _SEED["mission_event"].replace("'user')", "'agent_runtime')")
        assert _attempt(conn, ok, _params(tenant, "cloud", mission)) is None
        params = _params(tenant, "cloud", mission)
        assert _attempt(conn, _SEED["evidence_item"], params) is None
        assert _attempt(conn, "UPDATE platform.evidence_item SET label = 'disputed'") == (
            INSUFFICIENT_PRIVILEGE
        )
        for statement in (
            _SEED["policy_rule"],
            "UPDATE platform.policy_rule SET approval_ttl_seconds = 1",
            "DELETE FROM platform.policy_rule",
        ):
            assert _attempt(conn, statement, params) == INSUFFICIENT_PRIVILEGE


# ------------------------------------------------------------------------------- grants


def test_dispatch_functions_are_owned_hardened_and_not_public(engine: Engine) -> None:
    with _tx(engine) as conn:
        rows = conn.execute(
            text(
                "SELECT p.proname::text, pg_get_userbyid(p.proowner)::text, p.prosecdef, "
                "p.proconfig::text, pg_get_function_result(p.oid)::text "
                "FROM pg_proc p WHERE p.pronamespace = 'platform'::regnamespace "
                "AND p.proname::text IN ('claim_dispatch', 'due_missions')"
            )
        ).all()
        assert {r[0] for r in rows} == {"claim_dispatch", "due_missions"}
        for name, owner, secdef, config, result in rows:
            assert owner == "zogo_dispatcher", name
            assert secdef is True, name
            assert "search_path=platform, pg_temp" in config, name
            assert "payload" not in result, name  # tenant_id is allowed (decision 1)
        public = conn.execute(
            text(
                "SELECT count(*) FROM pg_proc p, LATERAL aclexplode(p.proacl) a "
                "WHERE p.proname::text IN ('claim_dispatch', 'due_missions') AND a.grantee = 0"
            )
        ).scalar_one()
        assert public == 0
        for role in ("anon", "authenticated", "service_role"):
            exists = conn.execute(
                text("SELECT count(*) FROM pg_roles WHERE rolname::text = :r"), {"r": role}
            ).scalar_one()
            if not exists:
                continue
            leaked = conn.execute(
                text(
                    "SELECT p.oid::regprocedure::text FROM pg_proc p WHERE "
                    "p.pronamespace::regnamespace::text IN ('platform','app_cloud','app_home') "
                    "AND has_function_privilege(:r, p.oid, 'EXECUTE')"
                ),
                {"r": role},
            ).all()
            assert leaked == [], (role, leaked)
        for role in APP_ROLES:
            for signature in (
                "platform.claim_dispatch(uuid,text,integer)",
                "platform.due_missions(integer)",
            ):
                allowed = conn.execute(
                    text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                    {"r": role, "f": signature},
                ).scalar_one()
                assert allowed is True, (role, signature)
        for role in ("zogo_platform", "zogo_identity_lookup"):
            denied = conn.execute(
                text(
                    "SELECT has_function_privilege(:r, "
                    "'platform.claim_dispatch(uuid,text,integer)', 'EXECUTE')"
                ),
                {"r": role},
            ).scalar_one()
            assert denied is False, role


def test_dispatcher_holds_exactly_the_privileges_the_functions_need(engine: Engine) -> None:
    with _tx(engine) as conn:
        role = conn.execute(
            text(
                "SELECT rolcanlogin, rolsuper, rolreplication, rolbypassrls, rolcreatedb, "
                "rolcreaterole FROM pg_roles WHERE rolname::text = 'zogo_dispatcher'"
            )
        ).one()
        assert not any(role), "zogo_dispatcher has a forbidden attribute"
        tables = (
            conn.execute(
                text(
                    "SELECT c.relname::text FROM pg_class c WHERE c.relnamespace = "
                    "'platform'::regnamespace AND c.relkind IN ('r','p','v','m','f') "
                    "AND has_any_column_privilege('zogo_dispatcher', c.oid, "
                    "'SELECT,INSERT,UPDATE,REFERENCES') ORDER BY 1"
                )
            )
            .scalars()
            .all()
        )
        assert tables == ["mission_dispatch"]
        columns = conn.execute(
            text(
                "SELECT a.attname::text, has_column_privilege('zogo_dispatcher', "
                "'platform.mission_dispatch'::regclass, a.attnum, 'SELECT') AS can_select, "
                "has_column_privilege('zogo_dispatcher', 'platform.mission_dispatch'::regclass, "
                "a.attnum, 'UPDATE') AS can_update, "
                "has_column_privilege('zogo_dispatcher', 'platform.mission_dispatch'::regclass, "
                "a.attnum, 'INSERT') AS can_insert FROM pg_attribute a "
                "WHERE a.attrelid = 'platform.mission_dispatch'::regclass AND a.attnum > 0 "
                "AND NOT a.attisdropped"
            )
        ).all()
        selectable = {c[0] for c in columns if c[1]}
        updatable = {c[0] for c in columns if c[2]}
        assert selectable == {
            "dispatch_id",
            "mission_id",
            "tenant_id",
            "app_id",
            "lease_epoch",
            "lease_expires_at",
            "attempts",
            "created_at",
        }
        assert updatable == {"lease_owner", "lease_epoch", "lease_expires_at", "attempts"}
        assert not any(c[3] for c in columns)


# --------------------------------------------------------------------------------- claim


def _claim(conn: Connection, dispatch: UUID, owner: str = "w1") -> list[Any]:
    return list(
        conn.execute(
            text(
                "SELECT dispatch_id, mission_id, lease_epoch FROM "
                "platform.claim_dispatch(:d, :o, 30)"
            ),
            {"d": dispatch, "o": owner},
        ).all()
    )


def test_claim_dispatch_epoch_expiry_and_app_scope(engine: Engine) -> None:
    tenant, dispatch = uuid4(), uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        params = _params(tenant, "cloud", mission, i=dispatch)
        assert _attempt(conn, _SEED["mission_dispatch"], params) is None
        # An app-role insert for another tenant or app is refused by RLS.
        other = _params(uuid4(), "cloud", mission)
        assert _attempt(conn, _SEED["mission_dispatch"], other) == INSUFFICIENT_PRIVILEGE

        first = _claim(conn, dispatch, "w1")
        assert [r.lease_epoch for r in first] == [1]
        assert _claim(conn, dispatch, "w2") == []  # lease still held
        assert (
            _attempt(
                conn,
                "UPDATE platform.mission_dispatch "
                "SET lease_expires_at = now() - interval '1 second' "
                "WHERE dispatch_id = :d",
                {"d": dispatch},
            )
            is None
        )
        second = _claim(conn, dispatch, "w2")
        assert [r.lease_epoch for r in second] == [2]
        row = conn.execute(
            text(
                "SELECT lease_owner, attempts FROM platform.mission_dispatch WHERE dispatch_id = :d"
            ),
            {"d": dispatch},
        ).one()
        assert (row.lease_owner, row.attempts) == ("w2", 2)

        # Another app (or no app) in scope cannot claim or list the row.
        _reset(conn)
        for app in ("home", None):
            _scope(conn, tenant, app)
            _as(conn, "zogo_app_home")
            assert _claim(conn, dispatch, "intruder") == []
            due = conn.execute(text("SELECT count(*) FROM platform.due_missions(10)")).scalar_one()
            assert due == 0
            _reset(conn)


def test_due_missions_lists_only_unleased_or_expired_rows_of_the_scoped_app(
    engine: Engine,
) -> None:
    tenant = uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant, "cloud")
        free, leased = uuid4(), uuid4()
        assert (
            _attempt(conn, _SEED["mission_dispatch"], _params(tenant, "cloud", mission, i=free))
            is None
        )
        mission2 = uuid4()
        assert (
            _attempt(conn, _SEED["mission_dispatch"], _params(tenant, "cloud", mission2, i=leased))
            is None
        )
        assert len(_claim(conn, leased)) == 1
        ids = {
            r[0] for r in conn.execute(text("SELECT dispatch_id FROM platform.due_missions(100)"))
        }
        assert free in ids and leased not in ids


def test_claim_dispatch_skips_a_row_locked_by_another_claimer(engine: Engine) -> None:
    tenant, app, mission, dispatch = uuid4(), f"it_{uuid4().hex[:12]}", uuid4(), uuid4()
    first = engine.connect()
    second = engine.connect()
    try:
        trans1, trans2 = first.begin(), second.begin()
        _scope(first, tenant, app)
        _as(first, "zogo_app_cloud")
        assert (
            _attempt(first, _SEED["mission_dispatch"], _params(tenant, app, mission, i=dispatch))
            is None
        )
        trans1.commit()

        trans1 = first.begin()
        _scope(first, tenant, app)
        _as(first, "zogo_app_cloud")
        assert [r.lease_epoch for r in _claim(first, dispatch, "w1")] == [1]  # row lock held

        _scope(second, tenant, app)
        _as(second, "zogo_app_cloud")
        second.exec_driver_sql("SET LOCAL lock_timeout = '3s'")
        started = time.monotonic()
        assert _claim(second, dispatch, "w2") == []  # skipped, not blocked
        assert time.monotonic() - started < 2.5
        trans2.rollback()

        trans1.rollback()  # the first claimer gives up: the row is claimable again
        trans2 = second.begin()
        _scope(second, tenant, app)
        _as(second, "zogo_app_cloud")
        assert [r.lease_epoch for r in _claim(second, dispatch, "w2")] == [1]
        trans2.commit()
    finally:
        first.close()
        second.close()
        with engine.begin() as cleanup:
            _scope(cleanup, tenant, app)
            cleanup.execute(
                text("DELETE FROM platform.mission_dispatch WHERE dispatch_id = :d"),
                {"d": dispatch},
            )


# --------------------------------------------------------------------- tenant isolation


def test_mission_tables_cross_tenant_negative(engine: Engine) -> None:
    """Every mission table: rows of tenant A/app cloud are invisible and untouchable elsewhere."""
    tenant_a, tenant_b = uuid4(), uuid4()
    with _tx(engine) as conn:
        mission = _seed_mission(conn, tenant_a, "cloud")
        seeded: dict[str, dict[str, Any]] = {"mission": _params(tenant_a, "cloud", mission)}
        for table in MISSION_TABLES[1:]:
            params = _params(tenant_a, "cloud", mission)
            if table == "policy_rule":
                _reset(conn)  # no app-role INSERT grant by design: seed as the migration role
                assert _attempt(conn, _SEED[table], params) is None
                _as(conn, "zogo_app_cloud")
            else:
                assert _attempt(conn, _SEED[table], params) is None, table
            seeded[table] = params
        _reset(conn)

        for table in MISSION_TABLES:
            count = f"SELECT count(*) FROM platform.{table}"  # noqa: S608
            _scope(conn, tenant_a, "cloud")
            _as(conn, "zogo_app_cloud")
            assert conn.execute(text(count)).scalar_one() >= 1, table  # control: visible
            _reset(conn)
            # Another tenant, same app. Another app, same tenant. Another app role.
            for tenant, app, role in (
                (tenant_b, "cloud", "zogo_app_cloud"),
                (tenant_a, "home", "zogo_app_cloud"),
                (tenant_a, "home", "zogo_app_home"),
                (None, None, "zogo_app_cloud"),
            ):
                _scope(conn, tenant, app)
                _as(conn, role)
                assert conn.execute(text(count)).scalar_one() == 0, (table, tenant, app, role)
                # Writing a row for tenant A while scoped elsewhere is refused (RLS, or no grant).
                assert _attempt(conn, _SEED[table], seeded[table]) == INSUFFICIENT_PRIVILEGE, (
                    table,
                    tenant,
                    app,
                    role,
                )
                _reset(conn)

        _scope(conn, tenant_b, "cloud")
        _as(conn, "zogo_app_cloud")
        updated = conn.execute(
            text("UPDATE platform.mission SET objective = 'x', version = 2 WHERE mission_id = :m"),
            {"m": mission},
        )
        assert updated.rowcount == 0
        _reset(conn)


# -------------------------------------------------------------------------- round trip


def _snapshot(conn: Connection) -> list[str]:
    """Catalog description of the platform schema. Every value is cast with ::text or format()."""
    queries = {
        "relation": "SELECT format('%s kind=%s owner=%s rls=%s force=%s acl=%s', c.relname::text, "
        "c.relkind::text, pg_get_userbyid(c.relowner)::text, c.relrowsecurity::text, "
        "c.relforcerowsecurity::text, c.relacl::text) FROM pg_class c "
        "WHERE c.relnamespace = 'platform'::regnamespace AND c.relkind::text IN ('r','p')",
        "column_acl": "SELECT format('%s.%s %s', c.relname::text, a.attname::text, a.attacl::text) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
        "WHERE c.relnamespace = 'platform'::regnamespace AND a.attacl IS NOT NULL",
        "constraint": "SELECT format('%s %s %s', c.relname::text, k.conname::text, "
        "pg_get_constraintdef(k.oid)) FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
        "WHERE c.relnamespace = 'platform'::regnamespace",
        "policy": "SELECT format('%s %s %s %s %s %s %s', tablename::text, policyname::text, "
        "permissive::text, cmd::text, roles::text, qual, with_check) FROM pg_policies "
        "WHERE schemaname::text = 'platform'",
        "trigger": "SELECT format('%s %s', c.relname::text, pg_get_triggerdef(t.oid)) "
        "FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE c.relnamespace = 'platform'::regnamespace AND NOT t.tgisinternal",
        "function": "SELECT format('%s owner=%s acl=%s', pg_get_functiondef(p.oid), "
        "pg_get_userbyid(p.proowner)::text, p.proacl::text) FROM pg_proc p "
        "WHERE p.pronamespace = 'platform'::regnamespace",
        "schema_acl": "SELECT n.nspacl::text FROM pg_namespace n "
        "WHERE n.nspname::text = 'platform'",
        "role": "SELECT format('%s login=%s super=%s bypass=%s repl=%s createdb=%s createrole=%s', "
        "rolname::text, rolcanlogin::text, rolsuper::text, rolbypassrls::text, "
        "rolreplication::text, rolcreatedb::text, rolcreaterole::text) FROM pg_roles "
        "WHERE rolname::text LIKE 'zogo\\_%'",
    }
    lines: list[str] = []
    for name, sql in queries.items():
        lines.extend(f"{name}: {row}" for row in sorted(conn.execute(text(sql)).scalars().all()))
    return lines


@pytest.mark.migration_roundtrip
def test_round_trip_after_owner_changes_leaves_zero_diff(engine: Engine) -> None:
    """upgrade head, downgrade to platform_0002 (as the owner-changed functions need), upgrade."""
    if os.environ.get("ZOGO_ALLOW_DESTRUCTIVE_TESTS") != "1":
        pytest.fail(
            "ZOGO_ALLOW_DESTRUCTIVE_TESTS=1 is required: the round trip downgrades to "
            "platform_0002, which drops the mission, cloud and home tables",
            pytrace=False,
        )
    with engine.connect() as conn:
        real = conn.execute(
            text("SELECT count(*) FROM platform.tenant WHERE NOT is_demo")
        ).scalar_one()
        conn.rollback()
    if real:
        pytest.fail(
            "platform.tenant holds non-demo tenants; refusing the round trip", pytrace=False
        )
    try:
        alembic_must_succeed("upgrade", "head")
        with engine.connect() as conn:
            before = _snapshot(conn)
            conn.rollback()
        assert any(line.startswith("function:") and "zogo_dispatcher" in line for line in before)
        alembic_must_succeed("downgrade", "platform_0002")
        with engine.connect() as conn:
            gone = conn.execute(text("SELECT to_regclass('platform.mission')")).scalar()
            functions = conn.execute(
                text(
                    "SELECT count(*) FROM pg_proc WHERE proname::text IN "
                    "('claim_dispatch','due_missions')"
                )
            ).scalar_one()
            conn.rollback()
        assert gone is None and functions == 0
        alembic_must_succeed("upgrade", "head")
        with engine.connect() as conn:
            after = _snapshot(conn)
            conn.rollback()
        assert before == after
        alembic_must_succeed("upgrade", "head")  # second upgrade is a no-op
    finally:
        migrate_and_seed()
