"""Tenant-scoped repositories and the audit service (Requirements 5.12, 6)."""

from platform_core.repositories.audit import AuditAction, AuditService
from platform_core.repositories.base import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    TenantRepository,
    require_found,
    validate_page,
)
from platform_core.repositories.errors import (
    AppendOnlyError,
    InvalidPageError,
    NotFound,
    TenantMismatchError,
)
from platform_core.repositories.platform import (
    AppInstallationRecord,
    AppInstallationRepository,
    AuditEventRecord,
    AuditRepository,
    MembershipRecord,
    MembershipRepository,
)

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "AppInstallationRecord",
    "AppInstallationRepository",
    "AppendOnlyError",
    "AuditAction",
    "AuditEventRecord",
    "AuditRepository",
    "AuditService",
    "InvalidPageError",
    "MembershipRecord",
    "MembershipRepository",
    "NotFound",
    "TenantMismatchError",
    "TenantRepository",
    "require_found",
    "validate_page",
]
