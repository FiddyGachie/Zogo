"""Fixture-only read and issue provider, clearly synthetic."""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
FIXTURE_ROOT = ROOT / "tests" / "fixtures" / "cloud"


class LocalFixtureAdapter:
    provider_id = "local_fixture"

    async def get_repository(self, full_name: str) -> dict[str, object]:
        name = full_name.replace("/", "_")
        return {
            "full_name": full_name,
            "default_branch": "main",
            "visibility": "public",
            "fixture": name,
        }

    async def resolve_ref(self, full_name: str, ref: str) -> str:
        text = f"{full_name}:{ref}".encode()
        return hashlib.sha1(text, usedforsecurity=False).hexdigest()

    async def list_tree(self, full_name: str, commit_sha: str) -> dict[str, object]:
        root = FIXTURE_ROOT / "seeded-repo-v1"
        if not root.is_dir():
            root = FIXTURE_ROOT / "demo-repo-v1"
        entries: list[dict[str, object]] = []
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.is_file() and "checksum" not in path.name:
                    rel = path.relative_to(root).as_posix()
                    entries.append(
                        {
                            "path": rel,
                            "mode": "100644",
                            "sha": hashlib.sha1(
                                path.read_bytes(), usedforsecurity=False
                            ).hexdigest(),
                        }
                    )
        return {"truncated": False, "entries": entries}

    async def read_blob(self, full_name: str, commit_sha: str, blob_sha: str) -> bytes:
        root = FIXTURE_ROOT / "seeded-repo-v1"
        if not root.is_dir():
            root = FIXTURE_ROOT / "demo-repo-v1"
        if not root.is_dir():
            return b""
        for path in root.rglob("*"):
            if (
                path.is_file()
                and hashlib.sha1(path.read_bytes(), usedforsecurity=False).hexdigest() == blob_sha
            ):
                return path.read_bytes()
        return b""

    async def find_issues_by_marker(self, full_name: str, marker: str) -> list[dict[str, object]]:
        return []

    async def get_issue(self, full_name: str, issue_number: int) -> dict[str, object]:
        return {"number": issue_number, "state": "open", "title": "", "body": ""}

    async def get_rate_limit(self) -> dict[str, object]:
        return {"remaining": 5000}


class LocalFixtureIssueWriter:
    def __init__(self) -> None:
        self.issues: dict[str, dict[str, object]] = {}
        self.calls = 0

    async def create_issue(
        self,
        full_name: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, object]:
        marker = next(
            (token for token in body.split() if token.startswith("<!--") and "zogo:" in token),
            idempotency_key,
        )
        if marker in self.issues:
            existing = self.issues[marker]
            return dict(existing)
        self.calls += 1
        number = len(self.issues) + 1
        issue = {
            "number": number,
            "url": f"fixture://issues/{number}",
            "title": title,
            "body": body,
            "state": "open",
            "already_existed": False,
        }
        self.issues[marker] = issue
        return issue
