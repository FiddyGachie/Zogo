"""Provider_Base_URL resolution from labels and the startup address check (Requirement 27)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from zogo_cloud.providers.address_guard import (
    AddressBlockedError,
    AddressResolutionError,
    Resolver,
    is_strict_environment,
    resolve_validated,
)
from zogo_cloud.settings import GITLAB_COM_BASE_URL, GITLAB_COM_LABEL, CloudSettings

logger = logging.getLogger(__name__)

GITLAB_VARIABLE = "ZOGO_CLOUD_GITLAB_BASE_URLS"
GITHUB_VARIABLE = "ZOGO_CLOUD_GIT_API_BASE_URL"


class ProviderBaseUrl(BaseModel):
    """A validated provider origin with optional path prefix; never taken from a request."""

    model_config = ConfigDict(frozen=True)

    provider_id: Literal["github", "gitlab"]
    label: str
    url: str
    scheme: str
    host: str
    port: int | None
    path_prefix: str


class ProviderBaseUrlBlocked(Exception):
    """Startup refusal. Carries the variable name and range name, never a host or address."""

    def __init__(self, variable: str, range_name: str) -> None:
        super().__init__(f"{variable} resolves to a blocked address range")
        self.variable = variable
        self.range_name = range_name


def _make(provider_id: Literal["github", "gitlab"], label: str, url: str) -> ProviderBaseUrl:
    parts = urlsplit(url)
    return ProviderBaseUrl(
        provider_id=provider_id,
        label=label,
        url=url.rstrip("/"),
        scheme=parts.scheme,
        host=parts.hostname or "",
        port=parts.port,
        path_prefix=parts.path.rstrip("/"),
    )


def build_gitlab_base_urls(settings: CloudSettings) -> Mapping[str, ProviderBaseUrl]:
    """Frozen label -> base URL mapping: ``gitlab-com`` plus the validated allowlist."""
    entries = {GITLAB_COM_LABEL: _make("gitlab", GITLAB_COM_LABEL, GITLAB_COM_BASE_URL)}
    for item in settings.gitlab_instances:
        entries[item.label] = _make("gitlab", item.label, item.base_url)
    return MappingProxyType(entries)


def build_github_base_url(settings: CloudSettings) -> ProviderBaseUrl:
    return _make("github", "github", settings.git_api_base_url)


def lookup_base_url(base_urls: Mapping[str, ProviderBaseUrl], label: str) -> ProviderBaseUrl | None:
    """Resolve a stored label; unknown labels return ``None`` (no fallback, no URL echo)."""
    return base_urls.get(label)


def provider_base_url_blocked_event(
    provider_id: str, provider_instance: str | None, range_name: str
) -> dict[str, str | None]:
    """Audit_Event payload ``provider_base_url_blocked``: no host and no address (R27.6)."""
    return {
        "action": "provider_base_url_blocked",
        "provider_id": provider_id,
        "provider_instance": provider_instance,
        "range_name": range_name,
    }


def check_startup_hosts(settings: CloudSettings, resolver: Resolver) -> None:
    """Resolve the allowlist and GitHub hosts in staging and production (R27.7, R27.8).

    Raises ``ProviderBaseUrlBlocked`` when any address is blocked and logs a warning with the
    variable name only when a host cannot be resolved. Other environments skip the check.
    """
    if not is_strict_environment(settings.env):
        return
    targets = [(GITLAB_VARIABLE, item.base_url) for item in settings.gitlab_instances]
    targets.append((GITHUB_VARIABLE, settings.git_api_base_url))
    for variable, url in targets:
        host = urlsplit(url).hostname or ""
        try:
            resolve_validated(host, settings.env, resolver)
        except AddressBlockedError as exc:
            raise ProviderBaseUrlBlocked(variable, exc.range_name) from None
        except AddressResolutionError:
            logger.warning("provider host unresolved at startup: %s", variable)
