"""Body of ``GET /cloud/capabilities`` (R20.15, R30.4).

The body holds no Credential_Ref name, no credential, no resolved address and no base-URL path.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from .settings import GITLAB_COM_BASE_URL, GITLAB_COM_LABEL, CloudSettings

_LOCAL_ENVIRONMENTS = frozenset({"local", "test"})
SCAN_FORMATS = ("sarif", "pip_audit", "npm_audit")
FORECAST_HORIZON_OPTIONS = (7, 30, 90)
REMEDIATION_TYPES_BY_PROVIDER: dict[str, list[str]] = {
    "github": ["issue", "patch"],
    "gitlab": ["patch"],
    "local_fixture": ["patch"],
    "local_checkout": ["patch"],
}


def _ancestor_has_git_entry(cwd: Path) -> bool:
    return any((directory / ".git").exists() for directory in (cwd, *cwd.parents))


def _has_checkout_root(settings: CloudSettings, cwd: Path) -> bool:
    if settings.local_checkout_root:
        return Path(settings.local_checkout_root).is_dir()
    return _ancestor_has_git_entry(cwd)


def build_capabilities(
    settings: CloudSettings, *, cwd: Path | None = None, max_scan_bytes: int | None = None
) -> dict[str, object]:
    local_env = settings.env in _LOCAL_ENVIRONMENTS
    checkout_reason: str | None = None
    if not local_env:
        checkout_reason = "not_local_env"
    elif not _has_checkout_root(settings, cwd if cwd is not None else Path.cwd()):
        checkout_reason = "checkout_root_unavailable"
    instances = [
        {"label": GITLAB_COM_LABEL, "host": urlsplit(GITLAB_COM_BASE_URL).hostname},
        *(
            {"label": item.label, "host": urlsplit(item.base_url).hostname}
            for item in settings.gitlab_instances
        ),
    ]
    providers: list[dict[str, object]] = [
        {"provider_id": "github", "enabled": True, "reason": None},
        {"provider_id": "gitlab", "enabled": True, "reason": None, "instances": instances},
        {
            "provider_id": "local_fixture",
            "enabled": local_env,
            "reason": None if local_env else "not_local_env",
        },
        {
            "provider_id": "local_checkout",
            "enabled": checkout_reason is None,
            "reason": checkout_reason,
        },
    ]
    return {
        "providers": providers,
        "scan_formats": list(SCAN_FORMATS),
        "max_scan_bytes": (
            max_scan_bytes if max_scan_bytes is not None else settings.storage_max_object_bytes
        ),
        "forecast_horizon_days_options": list(FORECAST_HORIZON_OPTIONS),
        "remediation_types_by_provider": REMEDIATION_TYPES_BY_PROVIDER,
    }
