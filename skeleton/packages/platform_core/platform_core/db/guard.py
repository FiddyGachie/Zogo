"""Startup guard: the connected role must not bypass Row Level Security (Requirement 7.5)."""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence

from sqlalchemy import Connection, text

DEFAULT_SCHEMAS: tuple[str, ...] = ("platform",)

_logger = logging.getLogger(__name__)

_ROLE_ATTRIBUTES = text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
_APP_SCHEMAS = text(
    "SELECT nspname FROM pg_namespace WHERE left(nspname, 4) = 'app_' ORDER BY nspname"
)
_OWNED_RELATIONS = text(
    """
    SELECT n.nspname AS schema_name, c.relname AS relation_name
    FROM pg_class AS c
    JOIN pg_namespace AS n ON n.oid = c.relnamespace
    JOIN pg_roles AS r ON r.oid = c.relowner
    WHERE r.rolname = current_user AND n.nspname = ANY(:schemas)
    ORDER BY n.nspname, c.relname
    """
)


class RolePrivilegeError(Exception):
    """The connected role is privileged. ``violations`` lists each finding."""

    def __init__(self, violations: Sequence[str]) -> None:
        super().__init__("; ".join(violations))
        self.violations = tuple(violations)


def find_role_violations(conn: Connection, schemas: Sequence[str] = DEFAULT_SCHEMAS) -> list[str]:
    """Return one message per privilege problem of the connected role. Empty means safe."""
    if schemas is DEFAULT_SCHEMAS:
        schemas = (*schemas, *(row.nspname for row in conn.execute(_APP_SCHEMAS)))
    violations: list[str] = []
    row = conn.execute(_ROLE_ATTRIBUTES).one_or_none()
    if row is None:
        violations.append("connected role was not found in pg_roles")
    else:
        if row.rolsuper:
            violations.append("role is a superuser (rolsuper)")
        if row.rolbypassrls:
            violations.append("role has BYPASSRLS (rolbypassrls)")
    for owned in conn.execute(_OWNED_RELATIONS, {"schemas": list(schemas)}):
        violations.append(f"role owns relation {owned.schema_name}.{owned.relation_name}")
    return violations


def assert_role_unprivileged(conn: Connection, schemas: Sequence[str] = DEFAULT_SCHEMAS) -> None:
    """Raise ``RolePrivilegeError`` when the role is superuser, has BYPASSRLS or owns relations."""
    violations = find_role_violations(conn, schemas)
    if violations:
        raise RolePrivilegeError(violations)


def exit_if_role_privileged(conn: Connection, schemas: Sequence[str] = DEFAULT_SCHEMAS) -> None:
    """Startup form of the guard: log each finding and exit with status 1."""
    try:
        assert_role_unprivileged(conn, schemas)
    except RolePrivilegeError as error:
        for violation in error.violations:
            _logger.error("privileged_database_role: %s", violation)
        sys.exit(1)
