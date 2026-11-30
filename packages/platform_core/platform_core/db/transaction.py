"""Tenant-scoped transaction: the transaction-local tenant setting is the first statement.

``set_config(name, value, true)`` is the bound-parameter form of ``SET LOCAL``. The value lives
until COMMIT or ROLLBACK, so it cannot persist on a pooled connection (Requirements 7.2, 7.3).
The third argument is always true here. Session-level setting is forbidden and a static test
enforces it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

TENANT_SETTING = "zogo.tenant_id"

_SET_TENANT = text("SELECT set_config('zogo.tenant_id', :tenant_id, true)")
_SET_APP = text("SELECT set_config('zogo.app_id', :app_id, true)")


class TenantScoped(Protocol):
    """Anything that carries a server-derived tenant id, such as ``RequestContext``."""

    @property
    def tenant_id(self) -> UUID: ...


@contextmanager
def tenant_transaction(engine: Engine, ctx: TenantScoped) -> Iterator[Session]:
    """Open one transaction whose first statement sets ``zogo.tenant_id`` for ``ctx``.

    Commits on normal exit and rolls back on any exception. Each call is exactly one
    transaction, so the setting and every dependent query share it.
    """
    tenant_id = ctx.tenant_id
    if not isinstance(tenant_id, UUID):
        raise TypeError("ctx.tenant_id must be a UUID")
    with Session(engine) as session, session.begin():
        session.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})
        yield session


class MissionScoped(TenantScoped, Protocol):
    @property
    def app_id(self) -> str: ...


@contextmanager
def scoped_transaction(engine: Engine, tenant_id: UUID, app_id: str) -> Iterator[Session]:
    """Open one transaction with tenant and app settings as its first statements."""

    if not isinstance(tenant_id, UUID):
        raise TypeError("tenant_id must be a UUID")
    if not app_id or "/" in app_id or "\\" in app_id:
        raise ValueError("app_id must be a valid app identifier")
    with Session(engine) as session, session.begin():
        session.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})
        session.execute(_SET_APP, {"app_id": app_id})
        yield session


@contextmanager
def app_transaction(engine: Engine, app_id: str) -> Iterator[Session]:
    """Open one transaction with only ``zogo.app_id`` set (no tenant).

    For the dispatch discovery functions, which are SECURITY DEFINER and filter by app. Tenant
    tables stay invisible: no tenant setting means RLS matches no row.
    """
    if not app_id or "/" in app_id or "\\" in app_id:
        raise ValueError("app_id must be a valid app identifier")
    with Session(engine) as session, session.begin():
        session.execute(_SET_APP, {"app_id": app_id})
        yield session
