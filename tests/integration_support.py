"""Migrate-and-seed helper shared by the integration suite (see conftest.py).

``test_migration_integration.py`` runs ``alembic downgrade base`` and ``upgrade head``, which
removes the demo seed data. Every other integration module therefore gets a module-scoped
fixture that migrates to head (no-op when current) and re-runs the idempotent, environment
guarded seed before its tests. The migration module manages its own schema and is excluded, but
it reseeds in its teardown through the same helper so later runs start from a seeded database.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import weakref
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from platform_core.db.engine import normalize_database_url
from platform_core.db.migrations_support import (
    LOCK_TIMEOUT_VARIABLE,
    ROLE_PASSWORD_VARIABLES,
    STATEMENT_TIMEOUT_VARIABLE,
)
from platform_core.repositories import MembershipRecord, MembershipRepository
from platform_core.seed.runner import enter_seed_role, seed_database
from platform_core.tenants import create_tenant
from sqlalchemy import (
    Connection,
    Delete,
    Engine,
    Select,
    Update,
    create_engine,
    event,
    insert,
    text,
)
from sqlalchemy.orm import Session, close_all_sessions
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[1]  # tests/integration_support.py -> repository root
ADMIN_URL = "ZOGO_TEST_ADMIN_DATABASE_URL"
SELF_MANAGED_MODULES = {"test_migration_integration"}
REDACTED = "[REDACTED]"
_URL_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://\S+")
_SENSITIVE_NAME = re.compile(r"^ZOGO_.*(URL|PASSWORD)", re.IGNORECASE)

# Hang protection. The per-test limits sit above these: an Alembic run (600 s) must end before
# the long per-test limit so its tree-kill and message win over pytest-timeout's process exit.
ALEMBIC_TIMEOUT_SECONDS = 600
ALEMBIC_TIMEOUT_EXIT_CODE = 124
DEFAULT_TEST_TIMEOUT_SECONDS = 300
MIGRATION_TEST_TIMEOUT_SECONDS = 1500
STATEMENT_TIMEOUT_MS = 60_000
LOCK_TIMEOUT_MS = 15_000
# A leaked open transaction (a failed test keeps its frames, and so its connection, alive in the
# traceback) would otherwise block the next ``alembic downgrade`` for ever. The server ends it.
IDLE_IN_TRANSACTION_TIMEOUT_MS = 120_000
_TIMEOUT_STATEMENTS = (
    f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}",
    f"SET lock_timeout = {LOCK_TIMEOUT_MS}",
    f"SET idle_in_transaction_session_timeout = {IDLE_IN_TRANSACTION_TIMEOUT_MS}",
)
_TIMEOUT_LISTENER_INSTALLED = False

# Server-side limits for the Alembic subprocess itself (skeleton/migrations/env.py reads
# them). A DDL
# statement blocked by a lock held in the test process fails after 20 s with a clear error.
MIGRATION_LOCK_TIMEOUT_MS = 20_000
MIGRATION_STATEMENT_TIMEOUT_MS = 300_000

# Destructive schema round trips (alembic downgrade/upgrade) are opt-in.
ROUNDTRIP_MARKER = "migration_roundtrip"
ROUNDTRIP_ENV = "ZOGO_RUN_MIGRATION_ROUNDTRIPS"

# Every engine built by ``create_test_engine``, so Alembic can start with none holding a lock.
_ENGINES: weakref.WeakSet[Engine] = weakref.WeakSet()


def _apply_server_timeouts(dbapi_connection: Any, _record: Any) -> None:
    """Session-level ``SET`` of plain Postgres timeouts on every new test connection.

    These are not ``zogo.*`` settings, and a session-level SET survives the Supabase session
    pooler (a dedicated server connection for the client session). ``SET LOCAL`` and
    ``set_config(..., true)`` inside a test still override them for one transaction.
    """
    cursor = dbapi_connection.cursor()
    try:
        for statement in _TIMEOUT_STATEMENTS:
            cursor.execute(statement)
    finally:
        cursor.close()
    dbapi_connection.commit()  # a rollback of the implicit transaction would undo the SETs


def install_server_timeouts() -> None:
    """Apply the timeouts to every engine of this process (also ``create_engine_for_url``).

    Registered once on the ``Engine`` class, so engines built by code under test get it too.
    Called from ``tests/integration/conftest.py``; unit tests never load that module.
    """
    global _TIMEOUT_LISTENER_INSTALLED
    if not _TIMEOUT_LISTENER_INSTALLED:
        event.listen(Engine, "connect", _apply_server_timeouts)
        _TIMEOUT_LISTENER_INSTALLED = True


def create_test_engine(url: str, **kwargs: Any) -> Engine:
    """``create_engine`` for integration tests: ``pool_pre_ping`` on and server timeouts set."""
    install_server_timeouts()
    kwargs.setdefault("pool_pre_ping", True)
    engine = create_engine(url, **kwargs)
    _ENGINES.add(engine)
    return engine


def release_test_connections() -> None:
    """Close every ORM session and dispose every engine made by ``create_test_engine``.

    Run before each Alembic subprocess. Disposing closes pooled (idle) connections and rolls
    back none that are checked out, which is why fixtures must not hold open transactions here.
    An engine stays usable afterwards: its next use opens a fresh pool.
    """
    close_all_sessions()
    for engine in list(_ENGINES):
        engine.dispose()


def describe_lock_holders(environ: Mapping[str, str] | None = None) -> str:
    """Other backends holding or awaiting locks on ZOGO tables, for a hang report.

    Uses a fresh short-lived connection with a 5 s statement timeout. Prints only pid, state,
    wait event, the first 80 characters of the query and the application name.
    """
    env = os.environ if environ is None else environ
    url = env.get(ADMIN_URL, "").strip()
    if not url:
        return "lock holders: unavailable (no admin URL)"
    sql = text(
        "SELECT DISTINCT a.pid, a.state, a.wait_event_type || ':' || a.wait_event AS wait_event, "
        "left(a.query, 80) AS query, a.application_name "
        "FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
        "JOIN pg_class c ON c.oid = l.relation JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE a.pid <> pg_backend_pid() AND a.datname = current_database() "
        "AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
        "AND n.nspname NOT LIKE 'pg_temp%' ORDER BY a.pid"
    )
    engine = create_engine(
        normalize_database_url(url, variable=ADMIN_URL),
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"options": "-c statement_timeout=5000"},
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(sql).all()
            conn.rollback()
    except Exception as exc:  # diagnostics must never mask the original failure
        return f"lock holders: query failed ({type(exc).__name__})"
    finally:
        engine.dispose()
    if not rows:
        return "lock holders: none found on ZOGO tables"
    lines = [
        f"pid={r.pid} state={r.state} wait_event={r.wait_event} "
        f"application_name={r.application_name!r} query={r.query!r}"
        for r in rows
    ]
    return redact("lock holders:\n" + "\n".join(lines), env)


class RlsOnlyMembershipRepository(MembershipRepository):
    """Test-only double with every app-level tenant guard removed (R7.9).

    It drops the query predicate (``_scope``) and the supplied-tenant check (``_check_tenant``),
    so the only thing left between a cross-tenant statement and the data is PostgreSQL RLS.
    """

    def _scope[S: (Select[Any], Update, Delete)](self, stmt: S) -> S:
        return stmt

    def _check_tenant(self, supplied: UUID | None) -> None:
        return None

    def add(self, entity: MembershipRecord) -> MembershipRecord:
        """Insert with the tenant the caller supplied, not the context tenant.

        The real ``add`` overwrites ``tenant_id`` with the context tenant, which would hide a
        cross-tenant write from RLS. The double sends the entity's own tenant so RLS WITH CHECK
        is the only guard.
        """
        self._check_tenant(entity.tenant_id)
        values = self._to_values(entity)
        values["tenant_id"] = entity.tenant_id
        stmt = insert(self.table).values(**values).returning(self.table)
        row = self._session.execute(stmt).mappings().one()
        return self._to_entity(row)


def build_alembic_env(environ: Mapping[str, str], admin_url: str) -> dict[str, str]:
    """Environment for an Alembic subprocess: admin URL, no dotenv, no role passwords."""
    env = dict(environ)
    env["ZOGO_MIGRATION_DATABASE_URL"] = admin_url
    env["ZOGO_SKIP_DOTENV"] = "1"
    env["ZOGO_ENV"] = "test"
    env[LOCK_TIMEOUT_VARIABLE] = str(MIGRATION_LOCK_TIMEOUT_MS)
    env[STATEMENT_TIMEOUT_VARIABLE] = str(MIGRATION_STATEMENT_TIMEOUT_MS)
    for variable in ROLE_PASSWORD_VARIABLES.values():
        env.pop(variable, None)
    return env


def redact(text: str, environ: Mapping[str, str]) -> str:
    """Mask URL-like strings and the values of ZOGO_*URL*/ZOGO_*PASSWORD* variables."""
    values = sorted(
        {v for k, v in environ.items() if _SENSITIVE_NAME.match(k) and v.strip()},
        key=len,
        reverse=True,
    )
    for value in values:
        text = text.replace(value, REDACTED)
    return _URL_LIKE.sub(REDACTED, text)


def format_failure(
    args: tuple[str, ...], done: subprocess.CompletedProcess[str], environ: Mapping[str, str]
) -> str:
    """Failure message with exit code and redacted stderr and stdout (tails only)."""
    return (
        f"alembic {' '.join(args)} failed (exit code {done.returncode})\n"
        f"--- stderr ---\n{redact(done.stderr or '', environ)[-3000:]}\n"
        f"--- stdout ---\n{redact(done.stdout or '', environ)[-3000:]}"
    )


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    """The single Alembic invocation used by every integration test and fixture."""
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; the integration tests require it", pytrace=False)
    command = [sys.executable, "-m", "alembic", *args]
    release_test_connections()
    process = subprocess.Popen(  # noqa: S603
        command,
        cwd=ROOT,
        env=build_alembic_env(os.environ, url),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=ALEMBIC_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        # ``subprocess.run(timeout=...)`` kills only the direct child. On Windows the venv
        # ``python.exe`` is a launcher whose real interpreter child keeps the output pipes open,
        # so the follow-up ``communicate()`` of ``run`` waits for as long as that child waits on a
        # database lock. Kill the whole tree and read what is left with a bounded wait.
        _kill_process_tree(process)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
        stderr = f"{stderr}\nalembic timed out after {ALEMBIC_TIMEOUT_SECONDS}s and was killed"
        return subprocess.CompletedProcess(command, ALEMBIC_TIMEOUT_EXIT_CODE, stdout, stderr)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _kill_process_tree(process: subprocess.Popen[str]) -> None:
    """Kill ``process`` and every descendant (``taskkill /T`` on Windows)."""
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=30,
        )
    process.kill()


def alembic_must_succeed(*args: str) -> str:
    done = run_alembic(*args)
    if done.returncode != 0:
        message = format_failure(args, done, os.environ)
        pytest.fail(f"{message}\n--- {describe_lock_holders()}", pytrace=False)
    return done.stdout


def ensure_demo_tenants(engine: Engine, *tenant_ids: UUID) -> None:
    """Create each tenant through the tenant factory (``is_demo=True``) and commit.

    Random test tenants need a ``platform.tenant`` row because ``platform.audit_event`` (and any
    other tenant-scoped table with a foreign key) references it. The factory runs as the RLS
    enforced seed role, like the seed script. Demo rows are the only tenants the destructive
    migration tests accept, and a repeat call leaves an existing row unchanged.
    """
    with engine.begin() as conn:
        enter_seed_role(conn)
        for tenant_id in tenant_ids:
            create_tenant(conn, tenant_id, f"it-{tenant_id.hex[:12]}", is_demo=True)


def new_demo_tenant(engine: Engine) -> UUID:
    """A fresh random tenant id that exists as a demo ``platform.tenant`` row."""
    tenant_id = uuid4()
    ensure_demo_tenants(engine, tenant_id)
    return tenant_id


MISSION_INSERT_SQL = (
    "INSERT INTO platform.mission (mission_id, tenant_id, app_id, mission_type, objective, "
    "state, state_reason, actor_issuer, actor_subject, correlation_id, idempotency_key, "
    "request_hash, deadline_at) VALUES (CAST(:mission_id AS uuid), CAST(:tenant_id AS uuid), "
    ":app_id, :mission_type, :objective, :state, :state_reason, :actor_issuer, :actor_subject, "
    ":correlation_id, :idempotency_key, :request_hash, now() + interval '1 day')"
)


def seed_mission(
    conn: Connection | Session,
    mission_id: UUID,
    tenant_id: UUID,
    app_id: str,
    *,
    mission_type: str = "reference_noop",
    objective: str = "objective",
    state: str = "queued",
    state_reason: str = "none",
    actor_issuer: str = "iss",
    actor_subject: str = "sub",
    correlation_id: str = "corr-seed-0001",
    idempotency_key: str | None = None,
    request_hash: str = "hash",
) -> None:
    """Insert one ``platform.mission`` row with every NOT NULL column set.

    ``state_reason`` must be in the ``mission_state_reason_check`` set (mission_engine_0004).
    The caller owns the transaction and the RLS scope. The offline test
    ``tests/unit/test_integration_seed_columns.py`` checks this statement against the migrated
    column definitions.

    The tenant is created first (``ensure_demo_tenants``, on its own committed connection of the
    same engine), so a later ``platform.audit_event`` write for the mission cannot violate
    ``audit_event_tenant_id_fkey``. A caller that needs an RLS-scoped row for a tenant that must
    stay unknown to the platform inserts the SQL itself.
    """
    bind = conn.get_bind() if isinstance(conn, Session) else conn
    ensure_demo_tenants(bind.engine, tenant_id)
    conn.execute(
        text(MISSION_INSERT_SQL),
        {
            "mission_id": str(mission_id),
            "tenant_id": str(tenant_id),
            "app_id": app_id,
            "mission_type": mission_type,
            "objective": objective,
            "state": state,
            "state_reason": state_reason,
            "actor_issuer": actor_issuer,
            "actor_subject": actor_subject,
            "correlation_id": correlation_id,
            "idempotency_key": idempotency_key or uuid4().hex,
            "request_hash": request_hash,
        },
    )


def migrate_and_seed() -> None:
    """Upgrade to head and run the idempotent seed as the test environment."""
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        return  # the tests themselves fail with a message naming the variable
    alembic_must_succeed("upgrade", "head")
    engine = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True
    )
    try:
        # Explicit environment: independent of the user's shell ZOGO_ENV.
        seed_database(engine, {"ZOGO_ENV": "test"})
    finally:
        engine.dispose()
