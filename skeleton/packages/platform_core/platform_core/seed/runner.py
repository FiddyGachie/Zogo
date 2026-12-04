"""Seed runner: demo tenants, memberships and installations (Requirements 14.6 to 14.8, 14.13).

Database role. The seed connects with the migration URL (the role that owns the schema; on
Supabase that is ``postgres``, which has BYPASSRLS). It must not write as that role, because a
BYPASSRLS role ignores even FORCE ROW LEVEL SECURITY. So ``enter_seed_role`` runs
``SET LOCAL ROLE zogo_platform`` inside the seed transaction (the migration grants the migration
role ``SET`` on it), then refuses to continue unless the effective role is not a superuser and
does not have BYPASSRLS. Every row is therefore written under the ``tenant_isolation`` policy:
the transaction is scoped to one tenant at a time and the policy's WITH CHECK validates each
inserted row. ``SET LOCAL`` ends with the transaction, so it is safe through a pooler.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from platform_core.db.guard import find_role_violations
from platform_core.seed import constants
from platform_core.tenants import create_tenant, scope_to_tenant

ENV_VARIABLE = "ZOGO_ENV"
ALLOWED_ENVIRONMENTS = frozenset({"local", "test"})
SEED_ROLE = "zogo_platform"

_INSERT_MEMBERSHIP = text(
    "INSERT INTO platform.membership (id, tenant_id, subject, issuer, role) "
    "VALUES (:id, :tenant_id, :subject, :issuer, :role) ON CONFLICT DO NOTHING RETURNING id"
)
_INSERT_INSTALLATION = text(
    "INSERT INTO platform.app_installation (id, tenant_id, app_id) "
    "VALUES (:id, :tenant_id, :app_id) ON CONFLICT DO NOTHING RETURNING id"
)


class SeedRefusedError(Exception):
    """The seed must not run in this environment. Nothing was written."""


class SeedRoleError(Exception):
    """The seed could not obtain an RLS-enforced role. Nothing was written."""


@dataclass(frozen=True)
class SeedResult:
    """Rows created by one run. All zero on a repeat run."""

    tenants: int
    memberships: int
    installations: int


def check_environment(environ: Mapping[str, str]) -> str:
    """Return the environment name, or raise ``SeedRefusedError`` unless it is local or test.

    Fails closed: ``staging``, ``production``, an unknown value and an unset ``ZOGO_ENV`` all
    refuse (Requirements 14.8, 14.13).
    """
    value = environ.get(ENV_VARIABLE, "").strip()
    if value not in ALLOWED_ENVIRONMENTS:
        raise SeedRefusedError(
            f"{ENV_VARIABLE} must be 'local' or 'test' to seed; refusing without writing"
        )
    return value


def enter_seed_role(conn: Connection) -> None:
    """Switch the open transaction to ``zogo_platform`` and verify RLS applies to it."""
    current = conn.execute(text("SELECT current_user::text")).scalar_one()
    if current != SEED_ROLE:
        try:
            conn.execute(text(f"SET LOCAL ROLE {SEED_ROLE}"))
        except DBAPIError:
            raise SeedRoleError(
                f"the connecting role cannot SET ROLE {SEED_ROLE}; run alembic upgrade head "
                "with the migration role first"
            ) from None
    violations = find_role_violations(conn)
    if violations:
        raise SeedRoleError("seed role is privileged: " + "; ".join(violations))


def run_seed(conn: Connection) -> SeedResult:
    """Write the seed rows on ``conn``, which must already be in an RLS-enforced role."""
    tenants = memberships = installations = 0
    for tenant in constants.TENANTS:
        if create_tenant(conn, tenant.id, tenant.name, is_demo=True):
            tenants += 1
        scope_to_tenant(conn, tenant.id)
        for membership in constants.MEMBERSHIPS:
            if membership.tenant_id != tenant.id:
                continue
            row = conn.execute(
                _INSERT_MEMBERSHIP,
                {
                    "id": membership.id,
                    "tenant_id": membership.tenant_id,
                    "subject": membership.subject,
                    "issuer": constants.LOCAL_ISSUER,
                    "role": membership.role,
                },
            ).first()
            memberships += row is not None
        for installation in constants.INSTALLATIONS:
            if installation.tenant_id != tenant.id:
                continue
            row = conn.execute(
                _INSERT_INSTALLATION,
                {
                    "id": installation.id,
                    "tenant_id": installation.tenant_id,
                    "app_id": installation.app_id,
                },
            ).first()
            installations += row is not None
    return SeedResult(tenants, memberships, installations)


def seed_database(engine: Engine, environ: Mapping[str, str]) -> SeedResult:
    """Check the environment, then seed in one transaction under ``zogo_platform``.

    The environment check comes first, so a refused run opens no connection and never reaches
    the Tenant_Factory.
    """
    check_environment(environ)
    with engine.begin() as conn:
        enter_seed_role(conn)
        return run_seed(conn)
