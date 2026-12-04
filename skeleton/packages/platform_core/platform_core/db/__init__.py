"""Database core: engines, tenant transactions and the privileged-role startup guard."""

from platform_core.db.engine import (
    AppEngines,
    DatabaseConfigError,
    UnknownAppError,
    create_engine_for_url,
    create_engines,
    create_platform_engine,
    normalize_database_url,
)
from platform_core.db.guard import (
    DEFAULT_SCHEMAS,
    RolePrivilegeError,
    assert_role_unprivileged,
    exit_if_role_privileged,
    find_role_violations,
)
from platform_core.db.transaction import (
    TENANT_SETTING,
    MissionScoped,
    TenantScoped,
    scoped_transaction,
    tenant_transaction,
)

__all__ = [
    "DEFAULT_SCHEMAS",
    "TENANT_SETTING",
    "AppEngines",
    "DatabaseConfigError",
    "RolePrivilegeError",
    "TenantScoped",
    "MissionScoped",
    "UnknownAppError",
    "assert_role_unprivileged",
    "create_engine_for_url",
    "create_engines",
    "create_platform_engine",
    "exit_if_role_privileged",
    "find_role_violations",
    "normalize_database_url",
    "tenant_transaction",
    "scoped_transaction",
]
