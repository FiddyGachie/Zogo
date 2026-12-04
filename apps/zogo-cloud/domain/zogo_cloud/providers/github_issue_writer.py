"""GitHub issue write adapter. The only Cloud provider write endpoint."""

from __future__ import annotations

import os

import httpx

from zogo_cloud.providers.http_client import GITHUB_API_VERSION


class GitHubIssueWriter:
    def __init__(self, base_url: str = "https://api.github.com", timeout_seconds: int = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.calls = 0

    async def create_issue(
        self,
        full_name: str,
        title: str,
        body: str,
        idempotency_key: str,
        credential_ref: str,
    ) -> dict[str, object]:
        secret = os.environ.get(credential_ref)
        if not secret:
            raise ValueError("issue_credential_missing")
        self.calls += 1
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/repos/{full_name}/issues",
                headers={
                    "Authorization": f"Bearer {secret}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                    "Idempotency-Key": idempotency_key,
                },
                json={"title": title, "body": body},
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}
