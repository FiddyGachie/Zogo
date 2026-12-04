"""The R29.4 checks, run through the real adapters and ``ProviderHttpClient``.

``run_checks`` is the only coroutine that sends requests. Every request goes through the
``CountingTransport`` of ``harness`` around the real ``PinnedTransport``, so the 60-request cap and
the GET/HEAD rule are enforced below the adapter. Check reasons are fixed words and provider error
codes. They never carry a response body, file content, URL or credential.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import secrets
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from zogo_cloud.providers.factory import ProviderFactory
from zogo_cloud.providers.github import GitHubAdapter
from zogo_cloud.providers.gitlab import GitLabAdapter
from zogo_cloud.providers.http_client import (
    GITHUB_API_VERSION,
    PinnedTransport,
    ProviderError,
    ProviderHttpClient,
    TransportFactory,
)
from zogo_cloud.providers.models import CredentialRejectedError, RepositoryMetadata, TreeEntry
from zogo_cloud.settings import (
    CloudSettings,
    CredentialBinding,
    GitlabInstance,
    parse_gitlab_base_urls,
)

from tests.integration.cloud_live.harness import (
    GITLAB_COM_LABEL,
    SCHEMA_VERSION,
    CheckResult,
    LiveConfig,
    LiveHarnessViolation,
    ProviderName,
    RequestCounter,
    counting_transport_factory,
    load_config,
    missing_variables,
    now_utc_text,
    overall_result,
    provider_adapter_sha256,
    skip_reason,
)

INVALID_CREDENTIAL_REF = "ZOGO_LIVE_INVALID_CREDENTIAL"
SMALL_BLOB_BYTES = 65_536
_PAGE_SIZE = 100
_SKIPPED = "stopped after the credential check rejected the credential"


@dataclass
class LiveRun:
    """What one provider run observed. ``executed`` is true only after requests were sent."""

    config: LiveConfig
    counter: RequestCounter
    host: str
    executed: bool = False
    checks: dict[str, CheckResult] = field(default_factory=dict)
    credential_result: str = "not_checked"
    credential_method: str | None = None
    credential_scopes: list[str] = field(default_factory=list)
    metadata: RepositoryMetadata | None = None
    commit_sha: str | None = None


def _default_inner(host: str, addresses: Any) -> Any:
    return PinnedTransport(addresses)


def build_settings(config: LiveConfig, environ: Mapping[str, str]) -> CloudSettings:
    """Settings for the harness: production strictness, the two credential refs bound."""
    env = "production"
    instances: tuple[GitlabInstance, ...] = ()
    instance = config.instance_label
    if config.provider_id == "gitlab" and instance not in (None, GITLAB_COM_LABEL):
        instances = parse_gitlab_base_urls(environ.get("ZOGO_CLOUD_GITLAB_BASE_URLS", ""), env)
    bindings = tuple(
        CredentialBinding(name=name, provider=config.provider_id, instance=instance)
        for name in (config.credential_ref, INVALID_CREDENTIAL_REF)
    )
    return CloudSettings.model_validate(
        {
            "env": env,
            "gitlab_instances": instances,
            "credential_bindings": bindings,
            "secret_fingerprint_key": SecretStr(base64.b64encode(os.urandom(32)).decode("ascii")),
        }
    )


def failure_reason(error: BaseException) -> str:
    """A fixed-word reason; provider text is never copied."""
    if isinstance(error, LiveHarnessViolation):
        return "harness refused a request"
    if isinstance(error, ProviderError):
        detail = f" ({error.reason})" if error.reason else ""
        return f"error code {error.code}{detail}"
    return f"unexpected {type(error).__name__}"


def _record_credential_error(run: LiveRun, error: BaseException) -> None:
    if isinstance(error, ProviderError):
        run.credential_result = error.code
        run.credential_scopes = list(getattr(error, "scopes", ()))
    else:
        run.credential_result = "harness_violation"


def _owner_part(full_name: str) -> str:
    return full_name.rsplit("/", 1)[0] if "/" in full_name else full_name


async def run_checks(
    config: LiveConfig,
    environ: Mapping[str, str],
    *,
    inner_factory: TransportFactory | None = None,
) -> LiveRun:
    """Run every R29.4 check for one provider and return what was observed."""
    credential = environ[config.credential_ref]
    counter = RequestCounter()
    settings = build_settings(config, environ)
    client = ProviderHttpClient(
        settings,
        transport_factory=counting_transport_factory(counter, inner_factory or _default_inner),
        environ={
            config.credential_ref: credential,
            INVALID_CREDENTIAL_REF: "zogo-live-invalid-" + secrets.token_hex(16),
        },
    )
    factory = ProviderFactory(settings, client=client)
    endpoint = factory.endpoint(config.provider_id, config.instance_label, config.credential_ref)
    run = LiveRun(config=config, counter=counter, host=endpoint.base_url.host)
    adapter = factory.adapter(
        config.provider_id,
        config.instance_label,
        config.credential_ref,
        attested=config.attest_read_only,
    )
    if not isinstance(adapter, GitHubAdapter | GitLabAdapter):  # pragma: no cover
        raise TypeError("factory returned a non-Git adapter")
    run.executed = True
    checks = run.checks
    repo = config.repository

    # -- Credential_Check and get_repository ----------------------------------------------
    # GitLab inspects the token before its first read; GitHub reads the scope header of the
    # first response, so its Credential_Check is known after get_repository.
    stopped = False
    if isinstance(adapter, GitLabAdapter):
        try:
            check = await adapter.inspect_credential()
            run.credential_result, run.credential_method = check.result, check.method
            run.credential_scopes = list(check.scopes)
        except (ProviderError, LiveHarnessViolation) as error:
            stopped = True
            _record_credential_error(run, error)
    if stopped:
        checks["get_repository"] = CheckResult("not_exercised", _SKIPPED)
    else:
        try:
            run.metadata = await adapter.get_repository(repo)
            checks["get_repository"] = CheckResult("passed", "repository metadata read")
        except (ProviderError, LiveHarnessViolation) as error:
            checks["get_repository"] = CheckResult("failed", failure_reason(error))
            if isinstance(error, CredentialRejectedError):
                _record_credential_error(run, error)
    if isinstance(adapter, GitHubAdapter) and adapter.credential_check is not None:
        github_check = adapter.credential_check
        run.credential_result, run.credential_method = github_check.result, github_check.method
        run.credential_scopes = list(github_check.scopes)
    if run.credential_result in {"read_only_verified", "scope_undetectable_attested"}:
        checks["credential_check"] = CheckResult("passed", f"result {run.credential_result}")
    else:
        checks["credential_check"] = CheckResult("failed", f"result {run.credential_result}")
    if run.metadata is None:
        return _stop(run)

    # -- resolve_ref, list_tree, read_blob -------------------------------------------------
    sha: str | None = None
    try:
        sha = await adapter.resolve_ref(repo, run.metadata.default_branch)
        run.commit_sha = sha
        checks["resolve_ref"] = CheckResult("passed", "default branch resolved to a commit")
    except (ProviderError, LiveHarnessViolation) as error:
        checks["resolve_ref"] = CheckResult("failed", failure_reason(error))

    entries: tuple[TreeEntry, ...] = ()
    if sha is not None:
        try:
            listing = await adapter.list_tree(repo, sha)
            entries = listing.entries
            if listing.truncated:
                checks["list_tree"] = CheckResult("failed", "listing was truncated")
            else:
                checks["list_tree"] = CheckResult("passed", "complete listing read")
        except (ProviderError, LiveHarnessViolation) as error:
            checks["list_tree"] = CheckResult("failed", failure_reason(error))
    else:
        checks["list_tree"] = CheckResult("not_exercised", "no commit to list")
    if config.provider_id == "gitlab" and len(entries) > _PAGE_SIZE:
        checks["list_tree_second_page"] = CheckResult(
            "passed", "listing returned more than 100 entries across pages"
        )
    elif config.provider_id == "gitlab":
        checks["list_tree_second_page"] = CheckResult(
            "not_exercised", "repository has 100 entries or fewer"
        )
    else:
        checks["list_tree_second_page"] = CheckResult(
            "not_exercised", "GitHub returns the tree in one response"
        )

    checks["read_blob"] = await _read_one_blob(adapter, repo, sha, entries)

    # -- marker search, rate limit ---------------------------------------------------------
    try:
        search = await adapter.find_issues_by_marker(repo, "zogo-live-" + secrets.token_hex(16))
        checks["find_issues_by_marker"] = (
            CheckResult("passed", "random marker matched no issue")
            if not search.issues
            else CheckResult("failed", "random marker matched an issue")
        )
    except (ProviderError, LiveHarnessViolation) as error:
        checks["find_issues_by_marker"] = CheckResult("failed", failure_reason(error))
    try:
        info = await adapter.get_rate_limit()
        checks["get_rate_limit"] = CheckResult("passed", f"rate limit source {info.source}")
    except (ProviderError, LiveHarnessViolation) as error:
        checks["get_rate_limit"] = CheckResult("failed", failure_reason(error))

    # -- error mapping ---------------------------------------------------------------------
    checks["invalid_credential"] = await _invalid_credential(factory, config, repo)
    checks["nonexistent_repository"] = await _nonexistent(adapter, repo)

    names = sorted(counter.rate_limit_headers)
    checks["rate_limit_headers"] = (
        CheckResult("passed", "rate limit header names observed")
        if names
        else CheckResult("not_exercised", "no rate limit header in any response")
    )
    return run


def _stop(run: LiveRun) -> LiveRun:
    for name in (
        "resolve_ref",
        "list_tree",
        "list_tree_second_page",
        "read_blob",
        "find_issues_by_marker",
        "get_rate_limit",
        "invalid_credential",
        "nonexistent_repository",
        "rate_limit_headers",
    ):
        run.checks.setdefault(name, CheckResult("not_exercised", _SKIPPED))
    return run


async def _read_one_blob(
    adapter: GitHubAdapter | GitLabAdapter, repo: str, sha: str | None, entries: Any
) -> CheckResult:
    if sha is None:
        return CheckResult("not_exercised", "no commit to read from")
    candidates = [
        entry
        for entry in entries
        if entry.type == "blob" and (entry.size is None or entry.size <= SMALL_BLOB_BYTES)
    ][:3]
    if not candidates:
        return CheckResult("failed", "no small file in the listing")
    last = "no blob read"
    for entry in candidates:
        try:
            data = await adapter.read_blob(repo, sha, entry.blob_sha, SMALL_BLOB_BYTES)
        except (ProviderError, LiveHarnessViolation) as error:
            return CheckResult("failed", failure_reason(error))
        if data is not None:
            return CheckResult("passed", "small file read and blob identifier verified")
        last = "file was over the size limit"
    return CheckResult("failed", last)


async def _invalid_credential(
    factory: ProviderFactory, config: LiveConfig, repo: str
) -> CheckResult:
    adapter = factory.adapter(config.provider_id, config.instance_label, INVALID_CREDENTIAL_REF)
    if not isinstance(adapter, GitHubAdapter | GitLabAdapter):  # pragma: no cover
        raise TypeError("factory returned a non-Git adapter")
    try:
        await adapter.get_repository(repo)
    except ProviderError as error:
        if error.code == "provider_credential_rejected":
            return CheckResult("passed", "error code provider_credential_rejected")
        return CheckResult("failed", failure_reason(error))
    except LiveHarnessViolation as error:
        return CheckResult("failed", failure_reason(error))
    return CheckResult("failed", "an invalid credential was accepted")


async def _nonexistent(adapter: GitHubAdapter | GitLabAdapter, repo: str) -> CheckResult:
    missing = f"{_owner_part(repo)}/zogo-live-nonexistent-{secrets.token_hex(8)}"
    try:
        await adapter.get_repository(missing)
    except ProviderError as error:
        if error.code == "repository_not_accessible":
            return CheckResult(
                "passed", "error code repository_not_accessible, same as an inaccessible one"
            )
        return CheckResult("failed", failure_reason(error))
    except LiveHarnessViolation as error:
        return CheckResult("failed", failure_reason(error))
    return CheckResult("failed", "a nonexistent repository was readable")


# --------------------------------------------------------------------------------------------
# Evidence document
# --------------------------------------------------------------------------------------------


def current_zogo_commit(root: Path) -> str:
    """HEAD of this repository; raises when it cannot be read (no evidence without it)."""
    completed = subprocess.run(  # noqa: S603
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    value = completed.stdout.strip()
    if len(value) != 40:
        raise RuntimeError("git did not return a commit")
    return value


def build_evidence(run: LiveRun, root: Path, zogo_commit: str) -> dict[str, Any]:
    """The Live_Evidence_File content (R29.5). Raises ``ValueError`` without a repository read."""
    metadata = run.metadata
    if metadata is None or run.commit_sha is None:
        raise ValueError("no repository read to describe")
    config = run.config
    public = metadata.visibility == "public"
    repository = (
        metadata.full_name
        if public
        else hashlib.sha256(metadata.full_name.encode("utf-8")).hexdigest()
    )
    if config.provider_id == "github":
        provider_instance, instance_kind, api_version = "github", None, GITHUB_API_VERSION
    else:
        label = config.instance_label or GITLAB_COM_LABEL
        provider_instance = label
        instance_kind = "gitlab.com" if label == GITLAB_COM_LABEL else "self_managed"
        api_version = "v4"
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": config.provider_id,
        "provider_instance": provider_instance,
        "instance_kind": instance_kind,
        "host": run.host,
        "repository": repository,
        "visibility": metadata.visibility,
        "executed_at": now_utc_text(),
        "commit_sha": run.commit_sha,
        "api_version": api_version,
        "provider_version": None,
        "credential_check": {
            "result": run.credential_result,
            "method": run.credential_method,
            "scopes": sorted(run.credential_scopes),
        },
        "transport": "network",
        "request_methods_seen": sorted(run.counter.methods_seen),
        "request_count": run.counter.count,
        "checks": {name: item.as_json() for name, item in sorted(run.checks.items())},
        "rate_limit_headers_seen": sorted(run.counter.rate_limit_headers),
        "zogo_commit": zogo_commit,
        "adapter_sha256": provider_adapter_sha256(root),
        "result": overall_result(run.checks, run.credential_result, run.counter),
    }


class LiveSession:
    """Runs each provider at most once per pytest session."""

    def __init__(self, environ: Mapping[str, str]) -> None:
        self._environ = environ
        self._runs: dict[str, LiveRun] = {}

    def get(self, provider_id: ProviderName) -> LiveRun:
        cached = self._runs.get(provider_id)
        if cached is not None:
            return cached
        missing = missing_variables(provider_id, self._environ)
        config = None if missing else load_config(provider_id, self._environ)
        if config is None:
            pytest.skip(skip_reason(provider_id, missing))
        run = asyncio.run(run_checks(config, self._environ))
        self._runs[provider_id] = run
        return run
