"""GitLab REST v4 read-only adapter over ``Provider_Http_Client`` (Requirement 26).

Like the GitHub adapter it is a thin mapper: it validates identifiers, builds a fixed path from
percent-encoded segments (the project path is one segment, ``group%2Fsub%2Fproject``), calls the
client and validates the body into a typed model. It holds no token and no base URL; the factory
gives it a ``ProviderEndpoint`` whose base URL came from the instance label. The client sends the
``PRIVATE-TOKEN`` header.

Credential check (R26.3 to R26.7): before the first repository request the adapter calls
``GET /personal_access_tokens/self`` and accepts only ``read_api``, ``read_repository`` and
``read_user``. Any other or unknown scope is ``credential_write_scope_detected`` and the adapter
sends nothing more with that credential. When inspection is unavailable (404, or 401/403 from the
inspection call) the attestation is required, and the check is recorded as
``scope_undetectable_attested`` with the Limitation ``credential_scope_unverified``.

``inspect_credential(previous)`` repeats the inspection (call it at the start of every
assessment). A changed result is exposed as ``credential_change_event``, an Audit_Event payload
with scope names only. The caller that owns the audit sink writes it (wired in task 29.3).

Issues come from the issues endpoint only. This module never reads change-request endpoints and
sends no request other than GET.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Final

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from zogo_cloud.providers.credential import (
    CODE_WRITE_SCOPE_DETECTED,
    CredentialCheck,
    CredentialRejection,
    classify_gitlab_scopes,
)
from zogo_cloud.providers.full_names import (
    FullNameError,
    validate_gitlab_full_name,
    validate_ref,
)
from zogo_cloud.providers.http_client import (
    CODE_CREDENTIAL_REJECTED,
    CODE_NOT_ACCESSIBLE,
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
from zogo_cloud.providers.pagination import PER_PAGE, collect_pages, gitlab_has_next
from zogo_cloud.settings import CloudSettings

__all__ = ["CREDENTIAL_SCOPE_UNVERIFIED", "GitLabAdapter", "credential_change_event"]

CREDENTIAL_SCOPE_UNVERIFIED: Final = "credential_scope_unverified"
"""Limitation code added to every assessment of an attested connection (R2.9, R26.5)."""

_API: Final = ("api", "v4")
_UNRESOLVED_STATUSES: Final = frozenset({400, 404, 409, 422})
_INSPECTION_UNAVAILABLE_STATUSES: Final = frozenset({401, 403, 404})
_INSPECTION_UNAVAILABLE_CODES: Final = frozenset({CODE_NOT_ACCESSIBLE, CODE_CREDENTIAL_REJECTED})
_KNOWN_VISIBILITY: Final = frozenset({"public", "private", "internal"})


class _TokenBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scopes: list[str] = []
    active: bool = True
    revoked: bool = False
    expires_at: str | None = None


class _ProjectBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path_with_namespace: str
    default_branch: str | None = None
    visibility: str | None = None


class _CommitBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str


class _TreeItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    path: str
    type: str
    mode: str


class _BlobBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sha: str | None = None
    encoding: str
    content: str


class _IssueBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    iid: int
    state: str
    title: str | None = None
    web_url: str | None = None
    description: str | None = None


_TREE_PAGE: Final = TypeAdapter(list[_TreeItem])
_ISSUE_PAGE: Final = TypeAdapter(list[_IssueBody])


def _validated[M: BaseModel](model: type[M], response: ProviderResponse) -> M:
    try:
        return model.model_validate(response.json())
    except ValidationError:
        raise unexpected_response() from None


def _project_segments(full_name: str, *tail: str) -> tuple[str, ...]:
    """``api/v4/projects/{full_name encoded as one segment}/...`` (probe P7)."""
    return (*_API, "projects", validate_gitlab_full_name(full_name), *tail)


def _issue_ref(body: _IssueBody) -> IssueRef:
    state = "open" if body.state == "opened" else body.state
    return IssueRef(number=body.iid, state=state, title=body.title or "", url=body.web_url)


def _token_expired(expires_at: str | None) -> bool:
    if expires_at is None:
        return False
    try:
        day = date.fromisoformat(expires_at[:10])
    except ValueError:
        raise unexpected_response() from None
    return day <= datetime.now(UTC).date()


def credential_change_event(
    provider_instance: str | None,
    previous: CredentialCheck,
    new_result: str,
    new_method: str | None,
    new_scopes: Sequence[str],
) -> dict[str, object]:
    """Audit_Event payload ``credential_check_changed`` (R26.6): names only, no token."""
    return {
        "action": "credential_check_changed",
        "provider_id": "gitlab",
        "provider_instance": provider_instance,
        "previous_result": previous.result,
        "previous_method": previous.method,
        "previous_scopes": list(previous.scopes),
        "new_result": new_result,
        "new_method": new_method,
        "new_scopes": list(new_scopes),
    }


class GitLabAdapter:
    provider_id = "gitlab"

    def __init__(
        self,
        client: ProviderHttpClient,
        endpoint: ProviderEndpoint,
        settings: CloudSettings,
        *,
        attested: bool = False,
    ) -> None:
        if endpoint.provider_id != "gitlab":
            raise ValueError("endpoint is not a gitlab endpoint")
        self._client = client
        self._ep = endpoint
        self._settings = settings
        self._attested = attested
        self._blocked: CredentialRejection | None = None
        self._last_check: CredentialCheck | None = None
        self._change_event: dict[str, object] | None = None

    # -- credential inspection ---------------------------------------------------------------

    @property
    def credential_check(self) -> CredentialCheck | None:
        """The most recent accepted check; ``None`` before the first inspection."""
        return self._last_check

    @property
    def credential_blocked(self) -> bool:
        return self._blocked is not None

    @property
    def limitations(self) -> tuple[str, ...]:
        """``credential_scope_unverified`` while the accepted check is an attestation."""
        check = self._last_check
        if check is not None and check.result == "scope_undetectable_attested":
            return (CREDENTIAL_SCOPE_UNVERIFIED,)
        return ()

    @property
    def credential_change_event(self) -> dict[str, object] | None:
        """Audit_Event payload of the last changed inspection result, or ``None``.

        The adapter has no audit sink; the caller writes this payload (task 29.3).
        """
        return self._change_event

    async def inspect_credential(
        self,
        previous: CredentialCheck | None = None,
        *,
        deadline: OperationDeadline | None = None,
    ) -> CredentialCheck:
        """Run the self-inspection now. Raises ``CredentialRejectedError`` when rejected.

        ``previous`` is the stored check of the connection; a different result, method or scope
        list (including a rejection) sets ``credential_change_event``.
        """
        if self._blocked is not None:
            raise CredentialRejectedError(self._blocked)
        deadline = deadline or self._client.new_deadline()
        self._change_event = None
        verdict = await self._run_inspection(deadline)
        if isinstance(verdict, CredentialCheck):
            self._record_change(previous, verdict.result, verdict.method, verdict.scopes)
            self._last_check = verdict
            return verdict
        self._record_change(previous, verdict.code, None, verdict.offending_scopes)
        if verdict.code == CODE_WRITE_SCOPE_DETECTED:
            self._blocked = verdict
        raise CredentialRejectedError(verdict)

    def _record_change(
        self,
        previous: CredentialCheck | None,
        result: str,
        method: str | None,
        scopes: Sequence[str],
    ) -> None:
        if previous is None:
            return
        if (previous.result, previous.method, previous.scopes) != (result, method, tuple(scopes)):
            self._change_event = credential_change_event(
                self._ep.provider_instance, previous, result, method, scopes
            )

    async def _run_inspection(
        self, deadline: OperationDeadline
    ) -> CredentialCheck | CredentialRejection:
        try:
            response = await self._client.get(
                self._ep, (*_API, "personal_access_tokens", "self"), deadline=deadline
            )
        except ProviderError as error:
            if (
                type(error) is ProviderError
                and error.code in _INSPECTION_UNAVAILABLE_CODES
                and error.http_status in _INSPECTION_UNAVAILABLE_STATUSES
            ):
                return classify_gitlab_scopes(False, (), self._attested)
            raise
        body = _validated(_TokenBody, response)
        if body.revoked or not body.active or _token_expired(body.expires_at):
            raise ProviderError(CODE_CREDENTIAL_REJECTED)
        return classify_gitlab_scopes(True, body.scopes, self._attested)

    async def _ready(self, deadline: OperationDeadline) -> None:
        """Inspect once, before the first repository request of this adapter (R26.7)."""
        if self._blocked is not None:
            raise CredentialRejectedError(self._blocked)
        if self._last_check is None:
            await self.inspect_credential(deadline=deadline)

    async def _get(
        self,
        segments: Sequence[str],
        deadline: OperationDeadline,
        *,
        query: Mapping[str, str] | None = None,
        blob_max_bytes: int | None = None,
    ) -> ProviderResponse:
        await self._ready(deadline)
        return await self._client.get(
            self._ep, segments, query=query, blob_max_bytes=blob_max_bytes, deadline=deadline
        )

    # -- read methods ------------------------------------------------------------------------

    async def get_repository(self, full_name: str) -> RepositoryMetadata:
        segments = _project_segments(full_name)
        deadline = self._client.new_deadline()
        body = _validated(_ProjectBody, await self._get(segments, deadline))
        if not body.default_branch:
            # An empty repository has no branch to assess (R25.3, R26.2).
            raise ProviderError(CODE_COMMIT_UNRESOLVED)
        # "internal" and any other value are unknown exposure downstream (R26.2).
        visibility = body.visibility if body.visibility in _KNOWN_VISIBILITY else "internal"
        try:
            return RepositoryMetadata.model_validate(
                {
                    "full_name": body.path_with_namespace,
                    "default_branch": body.default_branch,
                    "private": visibility != "public",
                    "visibility": visibility,
                }
            )
        except ValidationError:
            raise unexpected_response() from None

    async def resolve_ref(self, full_name: str, ref: str) -> CommitSha:
        validate_ref(ref)
        if ref in {".", ".."}:
            raise FullNameError("invalid ref")
        segments = _project_segments(full_name, "repository", "commits", ref)
        deadline = self._client.new_deadline()
        try:
            response = await self._get(segments, deadline)
        except ProviderError as error:
            if type(error) is ProviderError and error.http_status in _UNRESOLVED_STATUSES:
                raise ProviderError(CODE_COMMIT_UNRESOLVED) from None
            raise
        sha = parse_commit_sha(_validated(_CommitBody, response).id)
        if sha is None:
            raise ProviderError(CODE_COMMIT_UNRESOLVED)
        return sha

    async def list_tree(self, full_name: str, commit_sha: str) -> TreeListing:
        require_hex40(commit_sha, "commit_sha")
        segments = _project_segments(full_name, "repository", "tree")
        deadline = self._client.new_deadline()

        async def fetch(page: int) -> tuple[Sequence[_TreeItem], bool | None]:
            response = await self._get(
                segments,
                deadline,
                query={
                    "ref": commit_sha,
                    "recursive": "true",
                    "per_page": str(PER_PAGE),
                    "page": str(page),
                },
            )
            try:
                items = _TREE_PAGE.validate_python(response.json())
            except ValidationError:
                raise unexpected_response() from None
            return items, gitlab_has_next(response.headers)

        result = await collect_pages(fetch, max_pages=self._settings.git_max_pages)
        try:
            entries = tuple(
                TreeEntry.model_validate(
                    {"path": item.path, "mode": item.mode, "type": item.type, "sha": item.id}
                )
                for item in result.items
            )
        except ValidationError:
            raise unexpected_response() from None
        # GitLab entries carry no size; the byte cap is enforced on bytes read (R3.18).
        return TreeListing(commit_sha=commit_sha, entries=entries, truncated=not result.complete)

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
        segments = _project_segments(full_name, "repository", "blobs", blob_sha)
        deadline = self._client.new_deadline()
        response = await self._get(segments, deadline, blob_max_bytes=limit)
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
        segments = _project_segments(full_name, "issues")
        deadline = self._client.new_deadline()

        async def fetch(page: int) -> tuple[Sequence[_IssueBody], bool | None]:
            response = await self._get(
                segments,
                deadline,
                query={
                    "scope": "all",
                    "state": "all",
                    "order_by": "created_at",
                    "sort": "desc",
                    "per_page": str(PER_PAGE),
                    "page": str(page),
                },
            )
            try:
                return _ISSUE_PAGE.validate_python(response.json()), gitlab_has_next(
                    response.headers
                )
            except ValidationError:
                raise unexpected_response() from None

        result = await collect_pages(fetch, max_pages=self._settings.git_marker_search_pages)
        matches = tuple(
            _issue_ref(item) for item in result.items if marker in (item.description or "")
        )
        return MarkerSearch(issues=matches, window_exhausted=not result.complete)

    async def get_issue(self, full_name: str, issue_number: int) -> IssueRef | None:
        if isinstance(issue_number, bool) or issue_number < 1:
            raise ValueError("issue_number must be a positive integer")
        segments = _project_segments(full_name, "issues", str(issue_number))
        deadline = self._client.new_deadline()
        return _issue_ref(_validated(_IssueBody, await self._get(segments, deadline)))

    async def get_rate_limit(self) -> RateLimitInfo:
        """The last ``RateLimit-*`` observation for this credential, or ``unknown`` (R26.8)."""
        info = self._client.rate_limit_info(self._ep)
        try:
            return RateLimitInfo.model_validate(info)
        except ValidationError:
            raise unexpected_response() from None
