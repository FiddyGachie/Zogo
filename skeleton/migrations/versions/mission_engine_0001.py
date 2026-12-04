"""Mission-engine mission tables, RLS, constraints, triggers, grants and dispatch functions.

Revision ID: mission_engine_0001
Revises: platform_0002

Privilege ordering (same rule as platform_0001): every REVOKE and GRANT on the two dispatch
functions runs while the migration role still owns them. ``ALTER FUNCTION ... OWNER TO
zogo_dispatcher`` is the LAST statement that touches them, because afterwards the migration role
is neither owner nor grant-option holder and could no longer revoke or grant.

``zogo_dispatcher`` is a NOLOGIN role. It is created only when missing. For an existing role only
attributes that differ are altered, and the keywords SUPERUSER, REPLICATION and BYPASSRLS (and
their NO forms) are never emitted, because PostgreSQL 16+ rejects them from a non-superuser
CREATEROLE role. A ZOGO role that holds SUPERUSER, REPLICATION or BYPASSRLS fails the migration
with the named error ``zogo_role_attribute_forbidden``.

Downgrade runs ``SET LOCAL ROLE`` to the function owner before dropping the functions. Roles are
dropped only when ``ZOGO_MIGRATION_DROP_ROLES=1``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "mission_engine_0001"
down_revision: str | None = "platform_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ZOGO_ROLES = (
    "ARRAY['zogo_platform','zogo_app_cloud','zogo_app_home','zogo_identity_lookup',"
    "'zogo_dispatcher']"
)

_MISSION_TABLES = (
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

_READ_WRITE_TABLES = ("mission", "mission_task", "mission_dispatch", "approval", "action_intent")
_INSERT_ONLY_TABLES = (
    "mission_idempotency",
    "mission_task_dependency",
    "mission_required_rule",
    "action_receipt",
    "evidence_item",
    "verification_check",
    "policy_decision",
    "mission_event",
)
_SELECT_ONLY_TABLES = ("policy_rule",)
_APP_ROLES = ("zogo_app_cloud", "zogo_app_home")

# Functions this revision creates (trigger functions and the two dispatch functions).
_REVISION_FUNCTIONS = (
    "trg_mission_succeeded_guard",
    "trg_mission_terminal_final",
    "trg_version_bump",
    "trg_approval_immutable",
    "trg_event_append_only",
    "claim_dispatch",
    "due_missions",
)

CLAIM_SIGNATURE = "platform.claim_dispatch(uuid,text,integer)"
DUE_SIGNATURE = "platform.due_missions(integer)"

# Fails closed before anything is created or changed.
_GUARD_ROLE_ATTRIBUTES = """
DO $zogo$
DECLARE
  r text;
  rec pg_roles%ROWTYPE;
BEGIN
  FOREACH r IN ARRAY __ROLES__ LOOP
    SELECT * INTO rec FROM pg_roles WHERE rolname = r;
    IF FOUND AND (rec.rolsuper OR rec.rolreplication OR rec.rolbypassrls) THEN
      RAISE EXCEPTION
        'zogo_role_attribute_forbidden: role % has SUPERUSER=%, REPLICATION=%, BYPASSRLS=%',
        r::text, rec.rolsuper::text, rec.rolreplication::text, rec.rolbypassrls::text
        USING ERRCODE = 'insufficient_privilege';
    END IF;
  END LOOP;
END
$zogo$
"""

# CREATE names only attributes that PostgreSQL 16+ lets a CREATEROLE role name. An existing role
# gets an ALTER only for attributes that differ from the wanted values.
_ENSURE_DISPATCHER_ROLE = """
DO $zogo$
DECLARE
  rec pg_roles%ROWTYPE;
  fix text;
BEGIN
  SELECT * INTO rec FROM pg_roles WHERE rolname = 'zogo_dispatcher';
  IF NOT FOUND THEN
    CREATE ROLE zogo_dispatcher NOLOGIN NOCREATEDB NOCREATEROLE NOINHERIT;
  ELSE
    FOR fix IN
      SELECT f FROM (VALUES
        (rec.rolcanlogin, 'NOLOGIN'),
        (rec.rolcreatedb, 'NOCREATEDB'),
        (rec.rolcreaterole, 'NOCREATEROLE'),
        (rec.rolinherit, 'NOINHERIT')
      ) AS t(v, f) WHERE v
    LOOP
      BEGIN
        EXECUTE format('ALTER ROLE zogo_dispatcher %s', fix);
      EXCEPTION WHEN insufficient_privilege THEN
        RAISE EXCEPTION
          'zogo_role_attribute_forbidden: role zogo_dispatcher cannot be changed to %; '
          'change it as a privileged role and re-run', fix::text
          USING ERRCODE = 'insufficient_privilege';
      END;
    END LOOP;
  END IF;
END
$zogo$
"""

# Lets the migration role SET ROLE to zogo_dispatcher (owner change and downgrade drop).
_GRANT_SET_DISPATCHER = """
DO $zogo$
DECLARE
  can_set boolean;
BEGIN
  IF current_setting('server_version_num')::int >= 160000 THEN
    can_set := pg_has_role(current_user, 'zogo_dispatcher', 'SET');
  ELSE
    can_set := pg_has_role(current_user, 'zogo_dispatcher', 'MEMBER');
  END IF;
  IF NOT can_set THEN
    BEGIN
      IF current_setting('server_version_num')::int >= 160000 THEN
        EXECUTE format('GRANT zogo_dispatcher TO %I WITH INHERIT FALSE, SET TRUE', current_user);
      ELSE
        EXECUTE format('GRANT zogo_dispatcher TO %I', current_user);
      END IF;
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE EXCEPTION
        'zogo_role_attribute_forbidden: migration role % cannot be granted membership in '
        'zogo_dispatcher', current_user::text USING ERRCODE = 'insufficient_privilege';
    END;
  END IF;
END
$zogo$
"""

# Provider API roles (Supabase) must never reach the ZOGO schemas. Acts only when they exist.
# Schema privileges and schema-scoped default privileges only. Object privileges are revoked per
# object by revoke_provider_access_sql: an ``ALL ... IN SCHEMA`` revoke would fail on
# platform.memberships_for_subject, which zogo_identity_lookup owns since platform_0001.
_REVOKE_PROVIDER_ROLES = """
DO $zogo$
DECLARE
  r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      -- This revision only creates objects in platform. App schemas belong to their own
      -- revisions and may not exist at this point of a downgrade/upgrade cycle.
      IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'platform') THEN
        EXECUTE format('REVOKE ALL ON SCHEMA platform FROM %I', r);
        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
          IN SCHEMA platform REVOKE ALL ON TABLES FROM %I', current_user, r);
        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
          IN SCHEMA platform REVOKE ALL ON SEQUENCES FROM %I', current_user, r);
        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
          IN SCHEMA platform REVOKE ALL ON FUNCTIONS FROM %I', current_user, r);
      END IF;
    END IF;
  END LOOP;
END
$zogo$
"""

_CLAIM_DISPATCH = """
CREATE OR REPLACE FUNCTION platform.claim_dispatch(
    p_dispatch_id uuid,
    p_owner text,
    p_lease_seconds integer
)
RETURNS TABLE(dispatch_id uuid, mission_id uuid, lease_epoch integer)
LANGUAGE sql
SECURITY DEFINER
SET search_path = platform, pg_temp
AS $function$
    UPDATE platform.mission_dispatch d
    SET lease_owner = p_owner,
        lease_epoch = d.lease_epoch + 1,
        lease_expires_at = now() + make_interval(secs => p_lease_seconds),
        attempts = d.attempts + 1
    WHERE d.dispatch_id = (
        SELECT c.dispatch_id
        FROM platform.mission_dispatch c
        WHERE c.dispatch_id = p_dispatch_id
          AND c.app_id = NULLIF(current_setting('zogo.app_id', true), '')
          AND (c.lease_expires_at IS NULL OR c.lease_expires_at <= now())
        FOR UPDATE SKIP LOCKED
    )
    RETURNING d.dispatch_id, d.mission_id, d.lease_epoch
$function$
"""

_DUE_MISSIONS = """
CREATE OR REPLACE FUNCTION platform.due_missions(p_limit integer)
RETURNS TABLE(dispatch_id uuid, mission_id uuid)
LANGUAGE sql
SECURITY DEFINER
SET search_path = platform, pg_temp
AS $function$
    SELECT d.dispatch_id, d.mission_id
    FROM platform.mission_dispatch d
    WHERE d.app_id = NULLIF(current_setting('zogo.app_id', true), '')
      AND (d.lease_expires_at IS NULL OR d.lease_expires_at <= now())
    ORDER BY d.created_at
    LIMIT p_limit
$function$
"""

_TERMINAL_FINAL = """
CREATE OR REPLACE FUNCTION platform.trg_mission_terminal_final()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF OLD.state IN ('succeeded','failed','cancelled')
       AND NEW.state IS DISTINCT FROM OLD.state THEN
        RAISE EXCEPTION 'terminal mission state is immutable'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$function$
"""

_VERSION_BUMP = """
CREATE OR REPLACE FUNCTION platform.trg_version_bump()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF NEW.version IS DISTINCT FROM OLD.version + 1 THEN
        RAISE EXCEPTION 'mission version must equal old version + 1 (old %, new %)',
            OLD.version::text, NEW.version::text
            USING ERRCODE = 'check_violation';
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END
$function$
"""

_EVENT_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION platform.trg_event_append_only()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    RAISE EXCEPTION 'append-only table % cannot be updated, deleted or truncated',
        TG_TABLE_NAME::text USING ERRCODE = 'restrict_violation';
END
$function$
"""

_SUCCEEDED_GUARD = """
CREATE OR REPLACE FUNCTION platform.trg_mission_succeeded_guard()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF NEW.state = 'succeeded' THEN
        IF NOT EXISTS (
            SELECT 1 FROM platform.mission_required_rule r
            WHERE r.mission_id = NEW.mission_id
              AND r.required = true
        ) THEN
            RAISE EXCEPTION 'succeeded mission has no required verification snapshot';
        END IF;
        IF EXISTS (
            SELECT 1 FROM platform.mission_required_rule r
            WHERE r.mission_id = NEW.mission_id
              AND r.required = true
              AND NOT EXISTS (
                SELECT 1 FROM platform.verification_check c
                WHERE c.mission_id = r.mission_id
                  AND c.rule_id = r.rule_id
                  AND c.result = 'passed'
              )
        ) THEN
            RAISE EXCEPTION 'succeeded mission has an unmet required verification';
        END IF;
    END IF;
    RETURN NEW;
END
$function$
"""

_APPROVAL_IMMUTABLE = """
CREATE OR REPLACE FUNCTION platform.trg_approval_immutable()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF NEW.action_hash IS DISTINCT FROM OLD.action_hash
       OR NEW.action_summary::text IS DISTINCT FROM OLD.action_summary::text THEN
        RAISE EXCEPTION 'approval action hash and summary are immutable';
    END IF;
    RETURN NEW;
END
$function$
"""

_TRIGGERS = (
    "CREATE TRIGGER trg_mission_succeeded_guard BEFORE UPDATE OF state "
    "ON platform.mission FOR EACH ROW EXECUTE FUNCTION platform.trg_mission_succeeded_guard()",
    "CREATE TRIGGER trg_mission_terminal_final BEFORE UPDATE ON platform.mission "
    "FOR EACH ROW EXECUTE FUNCTION platform.trg_mission_terminal_final()",
    "CREATE TRIGGER trg_version_bump BEFORE UPDATE ON platform.mission "
    "FOR EACH ROW EXECUTE FUNCTION platform.trg_version_bump()",
    "CREATE TRIGGER trg_approval_immutable BEFORE UPDATE ON platform.approval "
    "FOR EACH ROW EXECUTE FUNCTION platform.trg_approval_immutable()",
    "CREATE TRIGGER trg_event_append_only BEFORE UPDATE OR DELETE ON platform.mission_event "
    "FOR EACH ROW EXECUTE FUNCTION platform.trg_event_append_only()",
    "CREATE TRIGGER trg_event_append_only_truncate BEFORE TRUNCATE ON platform.mission_event "
    "FOR EACH STATEMENT EXECUTE FUNCTION platform.trg_event_append_only()",
    "CREATE TRIGGER trg_event_append_only BEFORE UPDATE OR DELETE ON platform.audit_event "
    "FOR EACH ROW EXECUTE FUNCTION platform.trg_event_append_only()",
    "CREATE TRIGGER trg_event_append_only_truncate BEFORE TRUNCATE ON platform.audit_event "
    "FOR EACH STATEMENT EXECUTE FUNCTION platform.trg_event_append_only()",
)

_DROP_TRIGGERS = (
    "DROP TRIGGER IF EXISTS trg_event_append_only_truncate ON platform.audit_event",
    "DROP TRIGGER IF EXISTS trg_event_append_only ON platform.audit_event",
    "DROP TRIGGER IF EXISTS trg_event_append_only_truncate ON platform.mission_event",
    "DROP TRIGGER IF EXISTS trg_event_append_only ON platform.mission_event",
    "DROP TRIGGER IF EXISTS trg_approval_immutable ON platform.approval",
    "DROP TRIGGER IF EXISTS trg_version_bump ON platform.mission",
    "DROP TRIGGER IF EXISTS trg_mission_terminal_final ON platform.mission",
    "DROP TRIGGER IF EXISTS trg_mission_succeeded_guard ON platform.mission",
)

# The dispatcher is the owner of SECURITY DEFINER functions and is subject to FORCE RLS, so it
# needs its own policies. It has no table privilege beyond the listed columns and no login.
_DISPATCHER_POLICIES = (
    "CREATE POLICY dispatcher_select ON platform.mission_dispatch FOR SELECT "
    "TO zogo_dispatcher USING (true)",
    "CREATE POLICY dispatcher_update ON platform.mission_dispatch FOR UPDATE "
    "TO zogo_dispatcher USING (true) WITH CHECK (true)",
)

# Exactly what claim_dispatch and due_missions read and write. tenant_id is not readable.
_DISPATCHER_GRANTS = (
    "GRANT USAGE ON SCHEMA platform TO zogo_dispatcher",
    "GRANT SELECT (dispatch_id, mission_id, app_id, lease_epoch, lease_expires_at, "
    "attempts, created_at) ON platform.mission_dispatch TO zogo_dispatcher",
    "GRANT UPDATE (lease_owner, lease_epoch, lease_expires_at, attempts) "
    "ON platform.mission_dispatch TO zogo_dispatcher",
)

# Runs last: once the owner changes, the migration role can no longer revoke or grant on them.
_CHANGE_FUNCTION_OWNER = (
    "GRANT CREATE ON SCHEMA platform TO zogo_dispatcher",
    f"ALTER FUNCTION {CLAIM_SIGNATURE} OWNER TO zogo_dispatcher",
    f"ALTER FUNCTION {DUE_SIGNATURE} OWNER TO zogo_dispatcher",
    "REVOKE CREATE ON SCHEMA platform FROM zogo_dispatcher",
)

_AUDIT_APP_SCOPE_POLICY = """
CREATE POLICY audit_event_app_scope ON platform.audit_event AS RESTRICTIVE
TO zogo_app_cloud, zogo_app_home
USING (app_id = NULLIF(current_setting('zogo.app_id', true), ''))
WITH CHECK (app_id = NULLIF(current_setting('zogo.app_id', true), ''))
"""

_DROP_DISPATCH_FUNCTIONS = """
DO $zogo$
DECLARE
  sig text;
  owner_name text;
BEGIN
  FOREACH sig IN ARRAY ARRAY['platform.claim_dispatch(uuid,text,integer)',
                             'platform.due_missions(integer)'] LOOP
    SELECT pg_get_userbyid(p.proowner)::text INTO owner_name
    FROM pg_proc AS p WHERE p.oid = to_regprocedure(sig);
    IF owner_name IS NOT NULL THEN
      IF owner_name <> current_user::text THEN
        EXECUTE format('SET LOCAL ROLE %I', owner_name);
      END IF;
      EXECUTE format('DROP FUNCTION %s', sig);
      RESET ROLE;
    END IF;
  END LOOP;
END
$zogo$
"""


def _exec(sql: str) -> None:
    op.execute(sa.text(sql))


def upgrade() -> None:
    op.create_table(
        "mission",
        sa.Column("mission_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_type", sa.Text(), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("state_reason", sa.Text(), nullable=False),
        sa.Column("actor_issuer", sa.Text(), nullable=False),
        sa.Column("actor_subject", sa.Text(), nullable=False),
        sa.Column("correlation_id", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column("terminal_hook_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "char_length(objective) between 1 and 2000", name="mission_objective_length"
        ),
        sa.CheckConstraint(
            "state in ("
            "'queued','planning','running','awaiting_approval','verifying',"
            "'succeeded','failed','cancelled','needs_attention')",
            name="mission_state_check",
        ),
        # Not "mission_idempotency": a unique constraint creates an index, and indexes share the
        # relation namespace with the table of that name in the same schema (42P07).
        sa.UniqueConstraint(
            "tenant_id", "app_id", "idempotency_key", name="mission_idempotency_key_uq"
        ),
        schema="platform",
    )

    op.create_table(
        "mission_task",
        sa.Column("task_id", sa.UUID(), primary_key=True),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("tool_version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("idempotent_safe", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("correlation_id", sa.Text(), nullable=False),
        sa.Column("input_ref", sa.Text()),
        sa.Column("output_ref", sa.Text()),
        sa.CheckConstraint(
            "status in ("
            "'pending','running','awaiting_approval','succeeded','failed','skipped',"
            "'cancelled','needs_attention')",
            name="mission_task_status_check",
        ),
        sa.UniqueConstraint("mission_id", "name", name="mission_task_name_unique"),
        schema="platform",
    )
    op.create_index(
        "mission_task_one_running",
        "mission_task",
        ["mission_id"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
        schema="platform",
    )

    op.create_table(
        "mission_task_dependency",
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("depends_on_task_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("task_id", "depends_on_task_id"),
        schema="platform",
    )

    op.create_table(
        "mission_event",
        sa.Column("event_id", sa.UUID(), primary_key=True),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("correlation_id", sa.Text(), nullable=False),
        sa.Column("actor_issuer", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "actor_kind in ('user','system','agent_runtime')", name="mission_event_actor_kind_check"
        ),
        sa.UniqueConstraint("mission_id", "sequence", name="mission_event_sequence_unique"),
        schema="platform",
    )

    op.create_table(
        "mission_dispatch",
        sa.Column("dispatch_id", sa.UUID(), primary_key=True),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("lease_epoch", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("mission_id", name="mission_dispatch_unique"),
        schema="platform",
    )

    op.create_table(
        "mission_required_rule",
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("verifier", sa.Text(), nullable=False),
        sa.Column("expected", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("mission_id", "rule_id"),
        schema="platform",
    )

    op.create_table(
        "policy_rule",
        sa.Column("rule_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("approval_ttl_seconds", sa.Integer(), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        schema="platform",
    )

    op.create_table(
        "mission_idempotency",
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "app_id", "idempotency_key"),
        schema="platform",
    )
    op.create_table(
        "policy_decision",
        sa.Column("decision_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID()),
        sa.Column("action_context", sa.JSON(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("correlation_id", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "decision in ('allow','deny','require_approval')", name="policy_decision_check"
        ),
        schema="platform",
    )
    op.create_table(
        "approval",
        sa.Column("approval_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID()),
        sa.Column("action_hash", sa.Text(), nullable=False),
        sa.Column("action_summary", sa.JSON(), nullable=False),
        sa.Column("requester_issuer", sa.Text(), nullable=False),
        sa.Column("requester_subject", sa.Text(), nullable=False),
        sa.Column("approver_issuer", sa.Text()),
        sa.Column("approver_subject", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("action_hash ~ '^[0-9a-f]{64}$'", name="approval_action_hash_check"),
        sa.CheckConstraint(
            "status in ('pending','approved','denied','expired','consumed','withdrawn')",
            name="approval_status_check",
        ),
        schema="platform",
    )
    op.create_table(
        "action_intent",
        sa.Column("intent_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID()),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("action_hash", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("operation", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("approval_id", sa.UUID()),
        sa.Column("expected_state", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status in ("
            "'intended','receipted','confirmed_applied','confirmed_not_applied','unresolved')",
            name="action_intent_status_check",
        ),
        sa.UniqueConstraint(
            "tenant_id", "app_id", "idempotency_key", name="action_intent_idempotency"
        ),
        schema="platform",
    )
    op.create_table(
        "action_receipt",
        sa.Column("receipt_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("intent_id", sa.UUID(), nullable=False),
        sa.Column("provider_receipt_id", sa.Text()),
        sa.Column("provider_response_digest", sa.Text()),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "provider_receipt_id is not null or provider_response_digest is not null",
            name="action_receipt_identity_check",
        ),
        sa.UniqueConstraint("intent_id", name="action_receipt_intent_unique"),
        schema="platform",
    )
    op.create_table(
        "evidence_item",
        sa.Column("evidence_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("source", sa.Text()),
        sa.Column("locator", sa.Text()),
        sa.Column("checksum", sa.Text()),
        sa.Column("content_ref", sa.Text()),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("fresh_until", sa.DateTime(timezone=True)),
        sa.Column("confidence", sa.Numeric(3, 2)),
        sa.Column("classification", sa.Text()),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("collector", sa.Text()),
        sa.CheckConstraint(
            "label in ('observed','reported','inferred','assumed','disputed')",
            name="evidence_label_check",
        ),
        sa.CheckConstraint("confidence between 0 and 1", name="evidence_confidence_check"),
        schema="platform",
    )
    op.create_table(
        "verification_check",
        sa.Column("check_id", sa.UUID(), primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("expected", sa.JSON()),
        sa.Column("observed", sa.JSON()),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("evidence_ids", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "result in ('passed','failed','skipped')", name="verification_result_check"
        ),
        sa.UniqueConstraint("mission_id", "rule_id", name="verification_check_unique"),
        schema="platform",
    )

    for table in _MISSION_TABLES:
        _exec(f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY")
        _exec(f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY")
        # NULLIF keeps an empty setting (after set_config(..., '')) from raising on the uuid cast.
        _exec(
            f"""
            CREATE POLICY tenant_app_isolation ON platform.{table}
            USING (
                tenant_id = NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
                AND app_id = NULLIF(current_setting('zogo.app_id', true), '')
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
                AND app_id = NULLIF(current_setting('zogo.app_id', true), '')
            )
            """
        )
    _exec("ALTER TABLE platform.audit_event ADD COLUMN IF NOT EXISTS app_id text")
    _exec("ALTER TABLE platform.audit_event ADD COLUMN IF NOT EXISTS mission_id uuid")
    _exec("ALTER TABLE platform.audit_event ADD COLUMN IF NOT EXISTS actor_issuer text")
    _exec("ALTER TABLE platform.audit_event ADD COLUMN IF NOT EXISTS actor_kind text")

    # Roles first: fail closed, create if missing, let the migration role SET to it.
    _exec(_GUARD_ROLE_ATTRIBUTES.replace("__ROLES__", _ZOGO_ROLES))
    _exec(_ENSURE_DISPATCHER_ROLE)
    _exec(_GRANT_SET_DISPATCHER)

    # Trigger functions and triggers.
    for function_sql in (
        _SUCCEEDED_GUARD,
        _TERMINAL_FINAL,
        _VERSION_BUMP,
        _APPROVAL_IMMUTABLE,
        _EVENT_APPEND_ONLY,
    ):
        _exec(function_sql)
    for trigger_sql in _TRIGGERS:
        _exec(trigger_sql)

    # Application table privileges. No DELETE or TRUNCATE anywhere. mission_event and audit_event
    # are SELECT, INSERT. evidence_item has no UPDATE.
    for table in _READ_WRITE_TABLES:
        for role in _APP_ROLES:
            _exec(f"GRANT SELECT, INSERT, UPDATE ON platform.{table} TO {role}")
    for table in _INSERT_ONLY_TABLES:
        for role in _APP_ROLES:
            _exec(f"GRANT SELECT, INSERT ON platform.{table} TO {role}")
    for table in _SELECT_ONLY_TABLES:
        for role in _APP_ROLES:
            _exec(f"GRANT SELECT ON platform.{table} TO {role}")
    # audit_event: the tenant policy of platform_0001 stays; a RESTRICTIVE policy adds the app.
    for role in _APP_ROLES:
        _exec(f"GRANT SELECT, INSERT ON platform.audit_event TO {role}")
    _exec(_AUDIT_APP_SCOPE_POLICY)

    # Dispatcher: policies and the exact column privileges the two functions need.
    for statement in _DISPATCHER_POLICIES:
        _exec(statement)
    for statement in _DISPATCHER_GRANTS:
        _exec(statement)

    # Dispatch functions, still owned by the migration role.
    _exec(_CLAIM_DISPATCH)
    _exec(_DUE_MISSIONS)
    # 1. revoke PUBLIC, 2. revoke provider roles, 3. grant to app roles, 4. owner change last.
    _exec(f"REVOKE ALL ON FUNCTION {CLAIM_SIGNATURE} FROM PUBLIC")
    _exec(f"REVOKE ALL ON FUNCTION {DUE_SIGNATURE} FROM PUBLIC")
    _exec(_REVOKE_PROVIDER_ROLES)
    _exec(
        revoke_provider_access_sql(
            "platform", tables=_MISSION_TABLES, functions=_REVISION_FUNCTIONS
        )
    )
    for role in _APP_ROLES:
        _exec(f"GRANT EXECUTE ON FUNCTION {CLAIM_SIGNATURE} TO {role}")
        _exec(f"GRANT EXECUTE ON FUNCTION {DUE_SIGNATURE} TO {role}")
    for statement in _CHANGE_FUNCTION_OWNER:
        _exec(statement)


def downgrade() -> None:
    context = op.get_context()
    attrs = context.config.attributes if context.config is not None else {}

    for statement in _DROP_TRIGGERS:
        _exec(statement)
    _exec("DROP POLICY IF EXISTS audit_event_app_scope ON platform.audit_event")
    for role in _APP_ROLES:
        _exec(f"REVOKE SELECT, INSERT ON platform.audit_event FROM {role}")
    # The functions are owned by zogo_dispatcher: SET LOCAL ROLE to the owner, drop, RESET ROLE.
    _exec(_GRANT_SET_DISPATCHER)
    _exec(_DROP_DISPATCH_FUNCTIONS)
    _exec("REVOKE USAGE ON SCHEMA platform FROM zogo_dispatcher")
    for function in (
        "trg_event_append_only",
        "trg_approval_immutable",
        "trg_version_bump",
        "trg_mission_terminal_final",
        "trg_mission_succeeded_guard",
    ):
        _exec(f"DROP FUNCTION IF EXISTS platform.{function}()")
    for table in (
        "verification_check",
        "evidence_item",
        "action_receipt",
        "action_intent",
        "approval",
        "policy_decision",
        "mission_idempotency",
        "policy_rule",
        "mission_required_rule",
        "mission_dispatch",
        "mission_event",
        "mission_task_dependency",
        "mission_task",
        "mission",
    ):
        _exec(f"DROP TABLE IF EXISTS platform.{table} CASCADE")
    _exec("ALTER TABLE platform.audit_event DROP COLUMN IF EXISTS actor_kind")
    _exec("ALTER TABLE platform.audit_event DROP COLUMN IF EXISTS actor_issuer")
    _exec("ALTER TABLE platform.audit_event DROP COLUMN IF EXISTS mission_id")
    _exec("ALTER TABLE platform.audit_event DROP COLUMN IF EXISTS app_id")
    if attrs.get("zogo_drop_roles", False):
        _exec("DROP ROLE IF EXISTS zogo_dispatcher")
