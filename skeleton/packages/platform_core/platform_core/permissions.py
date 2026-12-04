"""Roles, permissions and the Role-to-permission matrix (Requirements 5.2, 5.10, 5.11).

This is the only module that defines the matrix. Bump ``MATRIX_VERSION`` on any change to it.
Checks are deterministic set membership; a missing pair is a denial.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

MATRIX_VERSION: Final = 1


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class Permission(StrEnum):
    TENANT_READ = "tenant.read"
    MEMBERSHIP_MANAGE = "membership.manage"
    APP_INSTALL = "app.install"
    APP_READ = "app.read"
    STORAGE_READ = "storage.read"
    STORAGE_WRITE = "storage.write"
    AUDIT_READ = "audit.read"


_ALL: Final = frozenset(Permission)

# Admin holds every permission at this version. The owner-only rule for changing owner roles is a
# rule on the target role, not a permission, and belongs to the membership management feature.
PERMISSION_MATRIX: Final[Mapping[Role, frozenset[Permission]]] = MappingProxyType(
    {
        Role.OWNER: _ALL,
        Role.ADMIN: _ALL,
        Role.MEMBER: frozenset(
            {
                Permission.TENANT_READ,
                Permission.APP_READ,
                Permission.STORAGE_READ,
                Permission.STORAGE_WRITE,
            }
        ),
        Role.VIEWER: frozenset(
            {Permission.TENANT_READ, Permission.APP_READ, Permission.STORAGE_READ}
        ),
    }
)


def is_allowed(role: Role, permission: Permission) -> bool:
    """Return True if and only if ``(role, permission)`` is in ``PERMISSION_MATRIX``."""
    return permission in PERMISSION_MATRIX.get(role, frozenset())


__all__ = [
    "MATRIX_VERSION",
    "PERMISSION_MATRIX",
    "Permission",
    "Role",
    "is_allowed",
]
