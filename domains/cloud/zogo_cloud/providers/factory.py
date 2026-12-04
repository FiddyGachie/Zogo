"""Provider factory: the one place that turns a stored connection into an adapter.

* The only module that imports ``local_fixture``, ``local_checkout`` and ``local_checkout_git``
  (enforced by ``scripts/validate_workspace.py``).
* The Provider_Base_URL comes from the stored ``provider_instance`` label and the settings, never
  from a request. ``ProviderEndpoint`` carries the label, the validated base URL and the
  Credential_Ref name, and no token.
* A repository is looked up inside the Request_Context tenant and app before anything else, so an
  identifier of another tenant is ``not_found`` before any adapter or provider request exists.
* A disabled provider raises ``ProviderError("provider_not_enabled")`` before any file or network
  access (R3.15, R30.12).
* An ``AssessmentRun`` owns one adapter. A credential that a run found to carry a write scope is
  never sent again by that run (R25.5, R26.7).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal
from uuid import UUID

from zogo_observability.redaction import Redactor

from zogo_cloud.providers.base_urls import (
    build_github_base_url,
    build_gitlab_base_urls,
    lookup_base_url,
)
from zogo_cloud.providers.credential import CredentialCheck
from zogo_cloud.providers.github import GitHubAdapter
from zogo_cloud.providers.gitlab import GitLabAdapter
from zogo_cloud.providers.http_client import (
    CODE_CREDENTIAL_REF_UNKNOWN,
    ProviderEndpoint,
    ProviderError,
    ProviderHttpClient,
)
from zogo_cloud.providers.local_checkout import (
    CommitResolver,
    Disabled,
    LocalCheckoutAdapter,
    build_local_checkout,
    is_local_environment,
)
from zogo_cloud.providers.local_checkout_git import GitCommitResolver
from zogo_cloud.providers.local_fixture import LocalFixtureAdapter
from zogo_cloud.providers.models import RepositoryMetadata
from zogo_cloud.settings import CloudSettings
from zogo_cloud.store import CloudStore, RepositoryRecord

__all__ = [
    "AdapterT",
    "AssessmentRun",
    "CODE_PROVIDER_NOT_ENABLED",
    "ConnectionCheck",
    "ProviderFactory",
]

logger = logging.getLogger(__name__)

CODE_PROVIDER_NOT_ENABLED: Final = "provider_not_enabled"
_ATTESTATION_RESULT: Final = "scope_undetectable_attested"

AdapterT = GitHubAdapter | GitLabAdapter | LocalFixtureAdapter | LocalCheckoutAdapter


def _not_enabled(reason: str) -> ProviderError:
    return ProviderError(CODE_PROVIDER_NOT_ENABLED, reason)


@dataclass(frozen=True)
class ConnectionCheck:
    """Result of the connect-time read: stored Credential_Check and the repository facts."""

    credential_check: dict[str, object] | None
    default_branch: str | None
    visibility: Literal["public", "private", "unknown"]
    canonical_full_name: str | None


def credential_check_record(
    check: CredentialCheck, *, attested_by: tuple[str, str] | None = None
) -> dict[str, object]:
    """Stored form of an accepted check: names of scopes only, never a token (R2.23)."""
    record: dict[str, object] = {
        "result": check.result,
        "method": check.method,
        "scopes": list(check.scopes),
        "checked_at": datetime.now(UTC).isoformat(),
    }
    if check.result == _ATTESTATION_RESULT:
        record["attested"] = True
        if attested_by is not None:
            record["attested_by"] = {"issuer": attested_by[0], "subject": attested_by[1]}
    return record


def _previous_check(stored: dict[str, object]) -> CredentialCheck | None:
    result = stored.get("result")
    method = stored.get("method")
    scopes = stored.get("scopes")
    if not isinstance(result, str) or not isinstance(method, str):
        return None
    names = tuple(str(item) for item in scopes) if isinstance(scopes, list) else ()
    return CredentialCheck(result, method, names)


class AssessmentRun:
    """One assessment's adapter. Create one per run; never share it between runs."""

    def __init__(
        self, record: RepositoryRecord, adapter: AdapterT, *, correlation_id: str, tenant_id: UUID
    ) -> None:
        self.record = record
        self.adapter = adapter
        self.correlation_id = correlation_id
        self.tenant_id = tenant_id
        self.credential_change_event: dict[str, object] | None = None

    async def begin(self, store: CloudStore) -> None:
        """Re-run the GitLab Credential_Check at the start of the run (R26.6, R2.23).

        A changed result, including a rejection, is written as an Audit_Event; the exception of
        a rejection still propagates so the run reads nothing.
        """
        adapter = self.adapter
        if not isinstance(adapter, GitLabAdapter):
            return
        previous = _previous_check(self.record.credential_check)
        try:
            check = await adapter.inspect_credential(previous)
        finally:
            event = adapter.credential_change_event
            if event is not None:
                self.credential_change_event = event
                store.record_audit_event(self.tenant_id, event, correlation_id=self.correlation_id)
        store.update_credential_check(
            self.tenant_id,
            self.record.repository_id,
            {**credential_check_record(check), **_kept_attestation(self.record.credential_check)},
        )


def _kept_attestation(stored: dict[str, object]) -> dict[str, object]:
    kept = stored.get("attested_by")
    return {"attested_by": kept} if kept is not None else {}


class ProviderFactory:
    """Builds endpoints and adapters from stored connections and the validated settings."""

    def __init__(
        self,
        settings: CloudSettings,
        *,
        client: ProviderHttpClient | None = None,
        redactor: Redactor | None = None,
        commit_resolver: CommitResolver | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or ProviderHttpClient(settings, redactor=redactor)
        self._commit_resolver: CommitResolver = commit_resolver or GitCommitResolver()
        self._gitlab_urls = build_gitlab_base_urls(settings)
        self._github_url = build_github_base_url(settings)

    # -- endpoint ------------------------------------------------------------------------

    def endpoint(
        self, provider_id: str, provider_instance: str | None, credential_ref: str | None
    ) -> ProviderEndpoint:
        """``ProviderEndpoint`` of a stored connection; label lookup only, no URL from callers."""
        if provider_id == "github":
            base = self._github_url
            instance: str | None = None
        elif provider_id == "gitlab":
            found = (
                lookup_base_url(self._gitlab_urls, provider_instance) if provider_instance else None
            )
            if found is None:
                raise _not_enabled("instance_not_allowed")
            base, instance = found, provider_instance
        else:
            raise _not_enabled("not_a_git_provider")
        if not credential_ref:
            raise ProviderError(CODE_CREDENTIAL_REF_UNKNOWN)
        return ProviderEndpoint(
            provider_id=provider_id,  # type: ignore[arg-type]
            provider_instance=instance,
            base_url=base,
            credential_ref=credential_ref,
        )

    # -- adapters ------------------------------------------------------------------------

    def adapter(
        self,
        provider_id: str,
        provider_instance: str | None,
        credential_ref: str | None,
        *,
        attested: bool = False,
    ) -> AdapterT:
        """A new adapter. Disabled providers raise ``provider_not_enabled`` first."""
        if provider_id == "local_fixture":
            if not is_local_environment(self._settings.env):
                raise _not_enabled("not_local_env")
            return LocalFixtureAdapter()
        if provider_id == "local_checkout":
            built = build_local_checkout(self._settings, self._commit_resolver)
            if isinstance(built, Disabled):
                raise _not_enabled(built.reason)
            return built
        endpoint = self.endpoint(provider_id, provider_instance, credential_ref)
        if provider_id == "github":
            return GitHubAdapter(self._client, endpoint, self._settings, attested=attested)
        return GitLabAdapter(self._client, endpoint, self._settings, attested=attested)

    # -- connect -------------------------------------------------------------------------

    async def check_connection(
        self,
        provider_id: str,
        provider_instance: str | None,
        full_name: str,
        credential_ref: str | None,
        *,
        attested: bool,
        attested_by: tuple[str, str],
    ) -> ConnectionCheck:
        """Credential_Check and metadata read through the real adapter (R2.5 to R2.8, R26.7).

        ``local_fixture`` and ``local_checkout`` are only gated: the fixture has nothing to
        check and the working copy is not read at connect time.
        """
        adapter = self.adapter(provider_id, provider_instance, credential_ref, attested=attested)
        if isinstance(adapter, GitLabAdapter):
            await adapter.inspect_credential()
        if not isinstance(adapter, GitHubAdapter | GitLabAdapter):
            return ConnectionCheck(None, None, "unknown", None)
        metadata: RepositoryMetadata = await adapter.get_repository(full_name)
        check = adapter.credential_check
        if check is None:  # pragma: no cover - a read that succeeded always set a check
            raise ProviderError("git_provider_unavailable", "unexpected_response")
        visibility: Literal["public", "private", "unknown"] = (
            "public"
            if metadata.visibility == "public"
            else "private"
            if metadata.visibility == "private"
            else "unknown"
        )
        return ConnectionCheck(
            credential_check_record(check, attested_by=attested_by),
            metadata.default_branch,
            visibility,
            metadata.full_name,
        )

    # -- assessment ----------------------------------------------------------------------

    def open_run(
        self,
        store: CloudStore,
        tenant_id: UUID,
        app_id: str,
        repository_id: UUID,
        *,
        correlation_id: str,
    ) -> AssessmentRun:
        """Resolve the repository inside the tenant and app, then build the run's one adapter.

        ``KeyError("not_found")`` for another tenant's or app's identifier, raised before any
        adapter, file or provider request exists.
        """
        store.scope(tenant_id, app_id)
        record = store.repository(tenant_id, repository_id)
        attested = (
            record.credential_check.get("result") == _ATTESTATION_RESULT
            or record.credential_check.get("attested") is True
        )
        adapter = self.adapter(
            record.provider_id,
            record.provider_instance,
            record.credential_ref,
            attested=attested,
        )
        return AssessmentRun(record, adapter, correlation_id=correlation_id, tenant_id=tenant_id)
