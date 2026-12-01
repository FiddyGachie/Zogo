"""Deterministic assessment and remediation verifiers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class VerificationResult:
    rule_id: str
    result: Literal["passed", "failed", "skipped"]
    reason: str


def cld_issue_present(issue: dict[str, object] | None) -> VerificationResult:
    if issue is None:
        return VerificationResult("cld.issue_present", "skipped", "fresh_issue_read_unavailable")
    if issue.get("state") != "open":
        return VerificationResult("cld.issue_present", "failed", "issue_not_present")
    return VerificationResult("cld.issue_present", "passed", "")


def cld_issue_content_matches(
    issue: dict[str, object] | None,
    expected_title: str,
    expected_body_hash: str,
    marker: str,
) -> VerificationResult:
    if issue is None:
        return VerificationResult(
            "cld.issue_content_matches", "skipped", "fresh_issue_read_unavailable"
        )
    import hashlib

    body = str(issue.get("body", ""))
    if (
        str(issue.get("title", "")) == expected_title
        and hashlib.sha256(body.encode("utf-8")).hexdigest() == expected_body_hash
        and marker in body
    ):
        return VerificationResult("cld.issue_content_matches", "passed", "")
    return VerificationResult("cld.issue_content_matches", "failed", "issue_content_mismatch")


def cld_patch_stored(
    payload: bytes | None, expected_checksum: str, max_bytes: int = 65536
) -> VerificationResult:
    if payload is None:
        return VerificationResult("cld.patch_stored", "skipped", "storage_read_unavailable")
    import hashlib

    if len(payload) <= max_bytes and hashlib.sha256(payload).hexdigest() == expected_checksum:
        return VerificationResult("cld.patch_stored", "passed", "")
    return VerificationResult("cld.patch_stored", "failed", "patch_checksum_or_size_mismatch")


ASSESSMENT_RULES = (
    "cld.evidence_complete",
    "cld.edges_cited",
    "cld.score_recomputation",
    "cld.no_secret_values",
    "cld.claims_policy",
    "cld.commit_pinned",
)
