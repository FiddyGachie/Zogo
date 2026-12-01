"""GitHub REST read-only adapter."""

from __future__ import annotations

import os

import httpx


class GitHubAdapter:
    provider_id = "github"

    def __init__(self, base_url: str = "https://api.github.com", timeout_seconds: int = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def _headers(self, credential_ref: str) -> dict[str, str]:
        secret = os.environ.get(credential_ref)
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        return headers

    async def get_repository(self, full_name: str, credential_ref: str = "") -> dict[str, object]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}",
                headers=self._headers(credential_ref),
            )
            if response.status_code in {403, 404}:
                raise ValueError("repository_not_accessible")
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}

    async def resolve_ref(self, full_name: str, ref: str, credential_ref: str = "") -> str:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}/commits/{ref}",
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            sha = data.get("sha") if isinstance(data, dict) else None
            if not isinstance(sha, str) or len(sha) != 40:
                raise ValueError("assessment_commit_unresolved")
            return sha

    async def list_tree(
        self, full_name: str, commit_sha: str, credential_ref: str = ""
    ) -> dict[str, object]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}/git/trees/{commit_sha}",
                params={"recursive": "1"},
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}

    async def read_blob(
        self, full_name: str, commit_sha: str, blob_sha: str, credential_ref: str = ""
    ) -> bytes:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}/git/blobs/{blob_sha}",
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("content"), str):
                raise ValueError("git_provider_unavailable")
            import base64

            return base64.b64decode(data["content"])

    async def find_issues_by_marker(
        self,
        full_name: str,
        marker: str,
        credential_ref: str = "",
    ) -> list[dict[str, object]]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}/issues",
                params={"state": "all", "per_page": 100},
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                return []
            return [
                issue
                for issue in data
                if isinstance(issue, dict) and marker in str(issue.get("body", ""))
            ]

    async def get_issue(
        self,
        full_name: str,
        issue_number: int,
        credential_ref: str = "",
    ) -> dict[str, object]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/repos/{full_name}/issues/{issue_number}",
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}

    async def get_rate_limit(self, credential_ref: str = "") -> dict[str, object]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                f"{self.base_url}/rate_limit",
                headers=self._headers(credential_ref),
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}
