"""Read-only Git and separate issue-writer protocols."""

from __future__ import annotations

from typing import Protocol

from zogo_cloud.providers.models import (
    CommitSha,
    IssueRef,
    MarkerSearch,
    RateLimitInfo,
    RepositoryMetadata,
    TreeListing,
)


class GitProviderAdapter(Protocol):
    """Read methods only. Returns typed models, never raw provider JSON (R25.2)."""

    async def get_repository(self, full_name: str) -> RepositoryMetadata: ...
    async def resolve_ref(self, full_name: str, ref: str) -> CommitSha: ...
    async def list_tree(self, full_name: str, commit_sha: str) -> TreeListing: ...
    async def read_blob(self, full_name: str, commit_sha: str, blob_sha: str) -> bytes | None: ...
    async def find_issues_by_marker(self, full_name: str, marker: str) -> MarkerSearch: ...
    async def get_issue(self, full_name: str, issue_number: int) -> IssueRef | None: ...
    async def get_rate_limit(self) -> RateLimitInfo: ...


class IssueWriter(Protocol):
    async def create_issue(
        self,
        full_name: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, object]: ...
