"""Dispatch functions return the tenant; app roles may call memberships_for_subject.

Revision ID: mission_engine_0003
Revises: home_safety_0001

Placed at the head, after ``home_safety_0001``. Inserting it between ``mission_engine_0002`` and
``cloud_security_0001`` would rewrite ``down_revision`` of a revision that databases may already
have applied. The chain keeps a single head.

1. ``platform.claim_dispatch`` and ``platform.due_missions`` return ``tenant_id`` too, so a worker
   discovers the tenant of a due dispatch and scopes its claim by it. Both stay SECURITY DEFINER,
   owned by ``zogo_dispatcher``, and filter to the caller's ``zogo.app_id``. The return type
   changes, so each function is dropped (as its owner) and created again.
   ``zogo_dispatcher`` gets column SELECT on ``tenant_id`` and nothing else new.
2. The app roles get EXECUTE on ``platform.memberships_for_subject`` so ``ActionExecutor`` can
   revalidate a membership from the worker. The function is owned by ``zogo_identity_lookup``, so
   the grant runs as its owner (``SET LOCAL ROLE``), after the PUBLIC revoke of platform_0001.

Privilege ordering (same rule as the earlier revisions): REVOKE and GRANT on a function come before
the owner change, which is the last statement that touches it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "mission_engine_0003"
down_revision: str | None = "home_safety_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CLAIM_SIGNATURE = "platform.claim_dispatch(uuid,text,integer)"
DUE_SIGNATURE = "platform.due_missions(integer)"
MEMBERSHIP_SIGNATURE = "platform.memberships_for_subject(text, text)"

# Named app roles. Further roles that follow the zogo_app_<app_id> convention are found in
# pg_roles at run time (see _GRANT_MEMBERSHIPS).
_APP_ROLES = ("zogo_app_cloud", "zogo_app_home")

_GRANT_SET_ROLE = """
DO $zogo$
DECLARE
  can_set boolean;
BEGIN
  IF current_setting('server_version_num')::int >= 160000 THEN
    can_set := pg_has_role(current_user, '__ROLE__', 'SET');
  ELSE
    can_set := pg_has_role(current_user, '__ROLE__', 'MEMBER');
  END IF;
  IF NOT can_set THEN
    BEGIN
      IF current_setting('server_version_num')::int >= 160000 THEN
        EXECUTE format('GRANT __ROLE__ TO %I WITH INHERIT FALSE, SET TRUE', current_user);
      ELSE
        EXECUTE format('GRANT __ROLE__ TO %I', current_user);
      END IF;
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE EXCEPTION
        'zogo_role_attribute_forbidden: migration role % cannot be granted membership in '
        '__ROLE__', current_user::text USING ERRCODE = 'insufficient_privilege';
    END;
  END IF;
END
$zogo$
"""

# Drops one function as its current owner. A function that does not exist is skipped.
_DROP_AS_OWNER = """
DO $zogo$
DECLARE
  owner_name text;
BEGIN
  SELECT pg_get_userbyid(p.proowner)::text INTO owner_name
  FROM pg_proc AS p WHERE p.oid = to_regprocedure('__SIGNATURE__');
  IF owner_name IS NOT NULL THEN
    IF owner_name <> current_user::text THEN
      EXECUTE format('SET LOCAL ROLE %I', owner_name);
    END IF;
    DROP FUNCTION __SIGNATURE__;
    RESET ROLE;
  END IF;
END
$zogo$
"""

_REVOKE_PROVIDER_ROLES = """
DO $zogo$
DECLARE
  r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON FUNCTION __SIGNATURE__ FROM %I', r);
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
RETURNS TABLE(dispatch_id uuid, mission_id uuid, lease_epoch integer, tenant_id uuid)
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
    RETURNING d.dispatch_id, d.mission_id, d.lease_epoch, d.tenant_id
$function$
"""

_DUE_MISSIONS = """
CREATE OR REPLACE FUNCTION platform.due_missions(p_limit integer)
RETURNS TABLE(dispatch_id uuid, mission_id uuid, tenant_id uuid)
LANGUAGE sql
SECURITY DEFINER
SET search_path = platform, pg_temp
AS $function$
    SELECT d.dispatch_id, d.mission_id, d.tenant_id
    FROM platform.mission_dispatch d
    WHERE d.app_id = NULLIF(current_setting('zogo.app_id', true), '')
      AND (d.lease_expires_at IS NULL OR d.lease_expires_at <= now())
    ORDER BY d.created_at
    LIMIT p_limit
$function$
"""

# The definitions of mission_engine_0001, restored on downgrade.
_OLD_CLAIM_DISPATCH = """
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

_OLD_DUE_MISSIONS = """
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

_CHANGE_FUNCTION_OWNER = (
    "GRANT CREATE ON SCHEMA platform TO zogo_dispatcher",
    f"ALTER FUNCTION {CLAIM_SIGNATURE} OWNER TO zogo_dispatcher",
    f"ALTER FUNCTION {DUE_SIGNATURE} OWNER TO zogo_dispatcher",
    "REVOKE CREATE ON SCHEMA platform FROM zogo_dispatcher",
)

# Runs as the function owner: the migration role holds no grant option on it. The roles are the
# named app roles plus every existing role that follows the zogo_app_<app_id> convention.
_GRANT_MEMBERSHIPS = """
DO $zogo$
DECLARE
  owner_name text;
  r text;
BEGIN
  SELECT pg_get_userbyid(p.proowner)::text INTO owner_name
  FROM pg_proc AS p WHERE p.oid = to_regprocedure('__SIGNATURE__');
  IF owner_name IS NULL THEN
    RAISE EXCEPTION 'platform.memberships_for_subject is missing; run platform_0001 first'
      USING ERRCODE = 'undefined_function';
  END IF;
  IF owner_name <> current_user::text THEN
    EXECUTE format('SET LOCAL ROLE %I', owner_name);
  END IF;
  FOR r IN
    SELECT rolname::text FROM pg_roles
    WHERE rolname::text LIKE 'zogo\\_app\\_%' ESCAPE '\\'
       OR rolname::text = ANY (ARRAY['zogo_app_cloud', 'zogo_app_home'])
    ORDER BY rolname::text
  LOOP
    EXECUTE format('__ACTION__', r);
  END LOOP;
  RESET ROLE;
END
$zogo$
"""


def _exec(sql: str) -> None:
    op.execute(sa.text(sql))


def _membership_statement(grant: bool) -> str:
    action = (
        f"GRANT EXECUTE ON FUNCTION {MEMBERSHIP_SIGNATURE} TO %I"
        if grant
        else f"REVOKE EXECUTE ON FUNCTION {MEMBERSHIP_SIGNATURE} FROM %I"
    )
    return _GRANT_MEMBERSHIPS.replace("__SIGNATURE__", MEMBERSHIP_SIGNATURE).replace(
        "__ACTION__", action
    )


def _replace_dispatch_functions(claim_sql: str, due_sql: str) -> None:
    # The dispatcher must be able to SET ROLE to drop, and the migration role to own the new
    # functions until the owner change at the end.
    _exec(_GRANT_SET_ROLE.replace("__ROLE__", "zogo_dispatcher"))
    for signature in (CLAIM_SIGNATURE, DUE_SIGNATURE):
        _exec(_DROP_AS_OWNER.replace("__SIGNATURE__", signature))
    _exec(claim_sql)
    _exec(due_sql)
    # 1. revoke PUBLIC, 2. revoke provider roles, 3. grant to app roles, 4. owner change last.
    for signature in (CLAIM_SIGNATURE, DUE_SIGNATURE):
        _exec(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        _exec(_REVOKE_PROVIDER_ROLES.replace("__SIGNATURE__", signature))
        for role in _APP_ROLES:
            _exec(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")
    for statement in _CHANGE_FUNCTION_OWNER:
        _exec(statement)


def upgrade() -> None:
    # tenant_id is the one column the dispatcher could not read before.
    _exec("GRANT SELECT (tenant_id) ON platform.mission_dispatch TO zogo_dispatcher")
    _replace_dispatch_functions(_CLAIM_DISPATCH, _DUE_MISSIONS)
    _exec(_GRANT_SET_ROLE.replace("__ROLE__", "zogo_identity_lookup"))
    _exec(_membership_statement(grant=True))


def downgrade() -> None:
    _exec(_GRANT_SET_ROLE.replace("__ROLE__", "zogo_identity_lookup"))
    _exec(_membership_statement(grant=False))
    _replace_dispatch_functions(_OLD_CLAIM_DISPATCH, _OLD_DUE_MISSIONS)
    _exec("REVOKE SELECT (tenant_id) ON platform.mission_dispatch FROM zogo_dispatcher")
