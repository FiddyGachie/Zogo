"""GitHub REST read-only adapter over ``Provider_Http_Client`` (Requirement 25).

The adapter is a thin mapper: it validates identifiers, builds a fixed path template from
percent-encoded segments, calls the client, and validates the body into a typed model. It holds no
connection, no token and no base URL; the factory gives it a ``ProviderEndpoint`` resolved from
the stored Repository_Connection. Only ``github.com`` is described: GitHub Enterprise Server is
not claimed (R25.8).

``X-OAuth-Scopes`` is evaluated on every response. After a write scope is seen, the adapter sends
no further request with that credential.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Final

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from zogo_cloud.providers.credential import (
    CODE_WRITE_SCOPE_DETECTED,
    CredentialCheck,
    CredentialRejection,
    classify_github_scopes,
)
from zogo_cloud.providers.full_names import (
    FullNameError,
    validate_github_full_name,
    validate_ref,
)
from zogo_cloud.providers.http_client import (
    GITHUB_API_VERSION,
    OperationDeadline,
    ProviderEndpoint,
    ProviderError,
    ProviderHttpClient,
    ProviderResponse,
    decode_base64_blob,
)
from zogo_cloud.providers.models import (
    CODE_COMMIT_UNRESOLVED,
    CommitSha,
    CredentialRejectedError,
    IssueRef,
    MarkerSearch,
    RateLimitInfo,
    RepositoryMetadata,
    TreeEntry,
    TreeListing,
    parse_commit_sha,
    require_hex40,
    unexpected_response,
)
from zogo_cloud.providers.pagination import PER_PAGE, collect_pages
from zogo_cloud.settings import CloudSettings

__all__ = ["GITHUB_API_VERSION", "GitHubAdapter"]

_UNRESOLVED_STATUSES: Final = frozenset({404, 409, 422})


class _RepositoryBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    full_name: str
    default_branch: str
    private: bool = False
    visibility: str | None = None


class _CommitBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sha: str


class _TreeBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tree: list[TreeEntry]
    truncated: bool = False


class _BlobBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sha: str | None = None
    encoding: str
    content: str


class _IssueBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    number: int
    state: str
    title: str | None = None
    html_url: str | None = None
    body: str | None = None
    pull_request: object | None = None


class _RateBucket(BaseModel):
    model_config = ConfigDict(extra="ignore")

    limit: int | None = None
    remaining: int | None = None
    reset: int | None = None


class _RateResources(BaseModel):
    model_config = ConfigDict(extra="ignore")

    core: _RateBucket


class _RateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resources: _RateResources


_ISSUE_PAGE: Final = TypeAdapter(list[_IssueBody])


def _validated[M: BaseModel](model: type[M], response: ProviderResponse) -> M:
    try:
        return model.model_validate(response.json())
    except ValidationError:
        raise unexpected_response() from None


def _repo_segments(full_name: str, *tail: str) -> tuple[str, ...]:
    owner, name = validate_github_full_name(full_name).split("/")
    return ("repos", owner, name, *tail)


def _issue_ref(body: _IssueBody) -> IssueRef:
    return IssueRef(number=body.number, state=body.state, title=body.title or "", url=body.html_url)


class GitHubAdapter:
    provider_id = "github"

    def __init__(
        self,
        client: ProviderHttpClient,
        endpoint: ProviderEndpoint,
        settings: CloudSettings,
        *,
        attested: bool = False,
    ) -> None:
        if endpoint.provider_id != "github":
            raise ValueError("endpoint is not a github endpoint")
        self._client = client
        self._ep = endpoint
        self._settings = settings
        self._attested = attested
        self._blocked: CredentialRejection | None = None
        self._last_check: CredentialCheck | None = None

    # -- credential inspection ---------------------------------------------------------------

    @property
    def credential_check(self) -> CredentialCheck | None:
        """The most recent accepted check; ``None`` before the first response."""
        return self._last_check

    @property
    def credential_blocked(self) -> bool:
        return self._blocked is not None

    def _inspect(self, response: ProviderResponse) -> None:
        raw = response.headers.get("x-oauth-scopes")
        scopes = (
            tuple(item.strip() for item in raw.split(",") if item.strip())
            if raw is not None
            else ()
        )
        verdict = classify_github_scopes(raw is not None, scopes, self._attested)
        if isinstance(verdict, CredentialCheck):
            self._last_check = verdict
            return
        if verdict.code == CODE_WRITE_SCOPE_DETECTED:
            self._blocked = verdict
        raise CredentialRejectedError(verdict)

    async def _get(
        self,
        segments: Sequence[str],
        deadline: OperationDeadline,
        *,
        query: Mapping[str, str] | None = None,
        blob_max_bytes: int | None = None,
    ) -> ProviderResponse:
        if self._blocked is not None:
            raise CredentialRejectedError(self._blocked)
        response = await self._client.get(
            self._ep, segments, query=query, blob_max_bytes=blob_max_bytes, deadline=deadline
        )
        self._inspect(response)
        return response

    # -- read methods ------------------------------------------------------------------------

    async def get_repository(self, full_name: str) -> RepositoryMetadata:
        deadline = self._client.new_deadline()
        response = await self._get(_repo_segments(full_name), deadline)
        body = _validated(_RepositoryBody, response)
        visibility = (
            body.visibility
            if body.visibility in {"public", "private", "internal"}
            else ("private" if body.private else "public")
        )
        try:
            return RepositoryMetadata.model_validate(
                {
                    "full_name": body.full_name,
                    "default_branch": body.default_branch,
                    "private": body.private,
                    "visibility": visibility,
                }
            )
        except ValidationError:
            raise unexpected_response() from None

    async def resolve_ref(self, full_name: str, ref: str) -> CommitSha:
        validate_ref(ref)
        if ref in {".", ".."}:
            raise FullNameError("invalid ref")
        deadline = self._client.new_deadline()
        try:
            response = await self._get(_repo_segments(full_name, "commits", ref), deadline)
        except ProviderError as error:
            if type(error) is ProviderError and error.http_status in _UNRESOLVED_STATUSES:
                raise ProviderError(CODE_COMMIT_UNRESOLVED) from None
            raise
        sha = parse_commit_sha(_validated(_CommitBody, response).sha)
        if sha is None:
            raise ProviderError(CODE_COMMIT_UNRESOLVED)
        return sha

    async def list_tree(self, full_name: str, commit_sha: str) -> TreeListing:
        require_hex40(commit_sha, "commit_sha")
        deadline = self._client.new_deadline()
        response = await self._get(
            _repo_segments(full_name, "git", "trees", commit_sha),
            deadline,
            query={"recursive": "1"},
        )
        body = _validated(_TreeBody, response)
        return TreeListing(
            commit_sha=commit_sha, entries=tuple(body.tree), truncated=body.truncated
        )

    async def read_blob(
        self,
        full_name: str,
        commit_sha: str,
        blob_sha: str,
        max_bytes: int | None = None,
    ) -> bytes | None:
        """The blob content, or ``None`` when it exceeds ``max_bytes`` (a ``too_large`` skip)."""
        require_hex40(commit_sha, "commit_sha")
        require_hex40(blob_sha, "blob_sha")
        limit = self._settings.max_file_bytes if max_bytes is None else max_bytes
        deadline = self._client.new_deadline()
        response = await self._get(
            _repo_segments(full_name, "git", "blobs", blob_sha),
            deadline,
            blob_max_bytes=limit,
        )
        if response.oversized:
            return None
        body = _validated(_BlobBody, response)
        if body.sha is not None and body.sha != blob_sha:
            raise unexpected_response()
        data = decode_base64_blob(body.encoding, body.content, limit)
        if data is None:
            return None
        digest = hashlib.sha1(  # noqa: S324 - Git object identifier, not a security hash
            b"blob %d\x00" % len(data) + data, usedforsecurity=False
        ).hexdigest()
        if digest != blob_sha:
            raise unexpected_response()
        return data

    async def find_issues_by_marker(self, full_name: str, marker: str) -> MarkerSearch:
        if not marker:
            raise ValueError("marker must not be empty")
        segments = _repo_segments(full_name, "issues")
        deadline = self._client.new_deadline()

        async def fetch(page: int) -> tuple[Sequence[_IssueBody], bool | None]:
            response = await self._get(
                segments,
                deadline,
                query={
                    "state": "all",
                    "sort": "created",
                    "direction": "desc",
                    "per_page": str(PER_PAGE),
                    "page": str(page),
                },
            )
            try:
                return _ISSUE_PAGE.validate_python(response.json()), None
            except ValidationError:
                raise unexpected_response() from None

        result = await collect_pages(fetch, max_pages=self._settings.git_marker_search_pages)
        matches = tuple(
            _issue_ref(item)
            for item in result.items
            if item.pull_request is None and marker in (item.body or "")
        )
        return MarkerSearch(issues=matches, window_exhausted=not result.complete)

    async def get_issue(self, full_name: str, issue_number: int) -> IssueRef | None:
        """The issue, or ``None`` when the number names a pull request (not an issue)."""
        if isinstance(issue_number, bool) or issue_number < 1:
            raise ValueError("issue_number must be a positive integer")
        deadline = self._client.new_deadline()
        response = await self._get(_repo_segments(full_name, "issues", str(issue_number)), deadline)
        body = _validated(_IssueBody, response)
        if body.pull_request is not None:
            return None
        return _issue_ref(body)

    async def get_rate_limit(self) -> RateLimitInfo:
        deadline = self._client.new_deadline()
        response = await self._get(("rate_limit",), deadline)
        core = _validated(_RateBody, response).resources.core
        reset: str | None = None
        if core.reset is not None:
            try:
                reset = datetime.fromtimestamp(core.reset, tz=UTC).isoformat()
            except (OverflowError, OSError, ValueError):
                raise unexpected_response() from None
        return RateLimitInfo(
            limit=core.limit,
            remaining=core.remaining,
            reset_at=reset,
            source="provider_endpoint",
        )
