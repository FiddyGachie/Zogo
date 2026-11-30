"""Remediation verifiers that require independent reads."""

from __future__ import annotations

from datetime import datetime

from . import VerificationResult, cld_issue_present, cld_patch_stored


def cld_fresh_snapshot(new_as_of: datetime | None, remediation_created_at: datetime) -> VerificationResult:
    if new_as_of is None:
        return VerificationResult("cld.fresh_snapshot", "skipped", "fresh_snapshot_unavailable")
    if new_as_of <= remediation_created_at:
        return VerificationResult("cld.fresh_snapshot", "failed", "snapshot_not_fresh")
    return VerificationResult("cld.fresh_snapshot", "passed", "")


def cld_finding_absent(
    new_findings: list[object],
    stable_key: str,
    resolved_package_count: int,
    evaluated_workflow_count: int,
) -> VerificationResult:
    if resolved_package_count + evaluated_workflow_count < 1:
        return VerificationResult("cld.finding_absent", "failed", "empty_ingestion")
    if any(getattr(finding, "stable_key", "") == stable_key for finding in new_findings):
        return VerificationResult("cld.finding_absent", "failed", "finding_still_present")
    return VerificationResult("cld.finding_absent", "passed", "")
