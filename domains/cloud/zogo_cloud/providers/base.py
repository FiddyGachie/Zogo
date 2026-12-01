"""Read-only Git and separate issue-writer protocols."""

from __future__ import annotations

from typing import Protocol


class GitProviderAdapter(Protocol):
    async def get_repository(self, full_name: str) -> dict[str, object]: ...
    async def resolve_ref(self, full_name: str, ref: str) -> str: ...
    async def list_tree(self, full_name: str, commit_sha: str) -> dict[str, object]: ...
    async def read_blob(self, full_name: str, commit_sha: str, blob_sha: str) -> bytes: ...
    async def find_issues_by_marker(
        self, full_name: str, marker: str
    ) -> list[dict[str, object]]: ...
    async def get_issue(self, full_name: str, issue_number: int) -> dict[str, object]: ...
    async def get_rate_limit(self) -> dict[str, object]: ...


class IssueWriter(Protocol):
    async def create_issue(
        self,
        full_name: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, object]: ...
