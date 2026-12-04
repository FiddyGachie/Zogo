"""Assessment verifiers for persisted Cloud evidence."""

from __future__ import annotations

from . import VerificationResult


def cld_evidence_complete(
    findings: list[object], edges: list[object], risk_items: list[object]
) -> VerificationResult:
    if any(not getattr(item, "evidence_ids", ()) for item in findings + edges + risk_items):
        return VerificationResult(
            "cld.evidence_complete", "failed", "finding_edge_or_risk_without_evidence"
        )
    return VerificationResult("cld.evidence_complete", "passed", "")


def cld_edges_cited(edges: list[object]) -> VerificationResult:
    for edge in edges:
        if not getattr(edge, "evidence_ids", ()) or not getattr(edge, "rule_id", ""):
            return VerificationResult("cld.edges_cited", "failed", "edge_missing_evidence_or_rule")
    return VerificationResult("cld.edges_cited", "passed", "")


def cld_commit_pinned(snapshot_commit: str, expected_commit: str) -> VerificationResult:
    if snapshot_commit != expected_commit:
        return VerificationResult("cld.commit_pinned", "failed", "snapshot_commit_changed")
    if len(snapshot_commit) != 40:
        return VerificationResult("cld.commit_pinned", "skipped", "commit_missing")
    return VerificationResult("cld.commit_pinned", "passed", "")
