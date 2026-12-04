"""Tenant_Factory: the single function that inserts a ``platform.tenant`` row (Requirement 14.12).

The seed script and later demo provisioning both call ``create_tenant``. The caller supplies a
connection whose current role is subject to Row Level Security (``zogo_platform``). The factory
scopes the transaction to the new tenant first, because the ``tenant_isolation`` policy only
allows a row whose ``id`` equals ``platform.current_tenant()``. The setting is transaction-local.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Connection, text

_SET_TENANT = text("SELECT set_config('zogo.tenant_id', :tenant_id, true)")

# DO NOTHING keeps an existing row unchanged, whatever name or is_demo the repeat call carries.
_INSERT_TENANT = text(
    "INSERT INTO platform.tenant (id, name, is_demo) VALUES (:id, :name, :is_demo) "
    "ON CONFLICT (id) DO NOTHING RETURNING id"
)

NAME_MIN_LENGTH = 1
NAME_MAX_LENGTH = 200


def scope_to_tenant(conn: Connection, tenant_id: UUID) -> None:
    """Set the transaction-local tenant for ``conn`` (never session-level)."""
    if not isinstance(tenant_id, UUID):
        raise TypeError("tenant_id must be a UUID")
    conn.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})


def create_tenant(conn: Connection, tenant_id: UUID, name: str, is_demo: bool = False) -> bool:
    """Insert a tenant unless ``tenant_id`` exists. Returns True when a row was created.

    ``is_demo`` defaults to false. An existing row with the same identifier is left unchanged.
    Must run inside a transaction. Leaves the transaction scoped to ``tenant_id``.
    """
    if not isinstance(tenant_id, UUID):
        raise TypeError("tenant_id must be a UUID")
    if not NAME_MIN_LENGTH <= len(name) <= NAME_MAX_LENGTH:
        raise ValueError(f"name length must be {NAME_MIN_LENGTH} to {NAME_MAX_LENGTH}")
    scope_to_tenant(conn, tenant_id)
    created = conn.execute(
        _INSERT_TENANT, {"id": tenant_id, "name": name, "is_demo": bool(is_demo)}
    ).first()
    return created is not None
