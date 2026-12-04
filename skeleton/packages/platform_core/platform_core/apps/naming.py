"""Per-app naming convention: the single source of per-app setting, role and schema names.

Requirement 9.10 and 9.11. The approval TTL name is only *named* here. Its meaning, default and
validation belong to mission-engine, and it is never required at startup.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

APP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
MIN_SECRET_LENGTH = 8
STRICT_ENVIRONMENTS = frozenset({"staging", "production"})


@dataclass(frozen=True)
class AppSettingNames:
    """Names derived from one ``app_id``."""

    app_id: str
    database_url: str
    storage_access_key: str
    storage_secret_key: str
    approval_ttl_seconds: str
    role: str
    schema: str

    @property
    def required_variables(self) -> tuple[str, ...]:
        """Variables that must be set at startup (the approval TTL is not one of them)."""
        return (self.database_url, self.storage_access_key, self.storage_secret_key)

    @property
    def secret_variables(self) -> tuple[str, ...]:
        """Variables whose values are secrets."""
        return (self.database_url, self.storage_access_key, self.storage_secret_key)

    @property
    def all_variables(self) -> tuple[str, ...]:
        """Every per-app variable name, including the one only named by the foundation."""
        return (*self.required_variables, self.approval_ttl_seconds)


@dataclass(frozen=True)
class AppSettingIssue:
    """A per-app configuration problem. Never carries the variable's value."""

    variable: str
    code: str  # "missing" | "too_short"
    message: str


def app_setting_names(app_id: str) -> AppSettingNames:
    """Return every per-app name for ``app_id``. Raises ``ValueError`` for an invalid id."""
    if not APP_ID_PATTERN.fullmatch(app_id):
        raise ValueError("app_id must match ^[a-z][a-z0-9_]{2,31}$")
    upper = app_id.upper()
    return AppSettingNames(
        app_id=app_id,
        database_url=f"ZOGO_DATABASE_URL_{upper}",
        storage_access_key=f"ZOGO_STORAGE_ACCESS_KEY_{upper}",
        storage_secret_key=f"ZOGO_STORAGE_SECRET_KEY_{upper}",
        approval_ttl_seconds=f"ZOGO_APPROVAL_TTL_SECONDS_{upper}",
        role=f"zogo_app_{app_id}",
        schema=f"app_{app_id}",
    )


def app_env(app_id: str, variable: str) -> str:
    """Return a per-app environment variable name for the status of a tool or setting."""
    names = app_setting_names(app_id)
    key = variable.lower()
    if key in {"database", "database_url"}:
        return names.database_url
    if key in {"storage_access", "storage_access_key"}:
        return names.storage_access_key
    if key in {"storage_secret", "storage_secret_key"}:
        return names.storage_secret_key
    if key in {"approval_ttl", "approval_ttl_seconds"}:
        return names.approval_ttl_seconds
    if key in {"role", "app_role"}:
        return names.role
    if key in {"schema", "app_schema"}:
        return names.schema
    raise ValueError(f"unknown app environment variable: {variable}")


def validate_app_settings(
    app_ids: Iterable[str],
    environ: Mapping[str, str],
    *,
    env: str | None = None,
) -> list[AppSettingIssue]:
    """Check the required per-app variables of every discovered app.

    Reports each missing (absent or empty) variable, and in ``staging`` and ``production`` each
    secret shorter than ``MIN_SECRET_LENGTH``. Messages never contain a value.
    """
    issues: list[AppSettingIssue] = []
    strict = env in STRICT_ENVIRONMENTS
    for app_id in sorted(set(app_ids)):
        names = app_setting_names(app_id)
        for variable in names.required_variables:
            value = environ.get(variable, "")
            if not value.strip():
                issues.append(AppSettingIssue(variable, "missing", "required variable is not set"))
            elif strict and variable in names.secret_variables and len(value) < MIN_SECRET_LENGTH:
                issues.append(
                    AppSettingIssue(
                        variable,
                        "too_short",
                        f"secret must be at least {MIN_SECRET_LENGTH} characters in {env}",
                    )
                )
    return issues
