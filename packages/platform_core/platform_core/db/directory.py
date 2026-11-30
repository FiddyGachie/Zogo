"""SQL implementation of ``PlatformDirectory`` (Requirements 5.3, 8.14, 18.1 to 18.5).

Membership lookup calls only ``platform.memberships_for_subject(issuer, subject)``, the
SECURITY DEFINER function owned by the NOLOGIN ``zogo_identity_lookup`` role. The API connects as
``zogo_platform``, which holds the only EXECUTE grant. Installed apps are read inside a
tenant-scoped transaction, so RLS applies.

``assume_role`` exists for tests and tooling that connect as the migration role (for example
through a session pooler): the statement ``SET LOCAL ROLE`` runs inside the transaction, so the
switch never outlives it. Only ``zogo_platform`` is accepted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from platform_core.db.transaction import tenant_transaction
from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership

ALLOWED_ASSUMED_ROLES: Final = frozenset({"zogo_platform"})

_MEMBERSHIPS = text(
    "SELECT tenant_id, tenant_name, role FROM platform.memberships_for_subject(:issuer, :subject)"
)
_INSTALLED = text(
    "SELECT app_id FROM platform.app_installation WHERE tenant_id = :tenant_id ORDER BY app_id"
)


@dataclass(frozen=True)
class _TenantScope:
    tenant_id: UUID


class SqlPlatformDirectory:
    """``PlatformDirectory`` backed by the platform engine."""

    def __init__(self, engine: Engine, *, assume_role: str | None = None) -> None:
        if assume_role is not None and assume_role not in ALLOWED_ASSUMED_ROLES:
            raise ValueError("assume_role is not allowed")
        self._engine = engine
        self._assume_role = assume_role

    def _enter_role(self, session: Session) -> None:
        if self._assume_role is not None:
            # The name is checked against a fixed allowlist in __init__, so it is not input.
            session.execute(text(f"SET LOCAL ROLE {self._assume_role}"))  # noqa: S608

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        with Session(self._engine) as session, session.begin():
            self._enter_role(session)
            rows = session.execute(_MEMBERSHIPS, {"issuer": issuer, "subject": subject}).all()
        return [
            Membership(tenant_id=row.tenant_id, tenant_name=row.tenant_name, role=Role(row.role))
            for row in rows
        ]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        with tenant_transaction(self._engine, _TenantScope(tenant_id)) as session:
            self._enter_role(session)
            return list(session.execute(_INSTALLED, {"tenant_id": tenant_id}).scalars())
