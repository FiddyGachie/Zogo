"""Pure proof-carrying mission report projection."""

from __future__ import annotations

from dataclasses import dataclass

from mission_core.domain.models import FindingWithoutEvidenceError, InconsistentReportError

from .canonical import canonical_json


@dataclass(frozen=True)
class ReportFinding:
    finding_id: str
    text: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class ReportCheck:
    rule_id: str
    required: bool
    result: str
    reason: str | None = None
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReportSnapshot:
    mission_id: str
    state: str
    objective: str
    findings: tuple[ReportFinding, ...]
    evidence: dict[str, dict[str, object]]
    uncertainties: tuple[str, ...] = ()
    checks: tuple[ReportCheck, ...] = ()


def build_report(snapshot: ReportSnapshot) -> dict[str, object]:
    for finding in snapshot.findings:
        if not finding.evidence_ids:
            raise FindingWithoutEvidenceError("finding has no evidence")
        for evidence_id in finding.evidence_ids:
            evidence = snapshot.evidence.get(evidence_id)
            if evidence is None:
                raise FindingWithoutEvidenceError("finding evidence missing")
            if not evidence.get("source") or not evidence.get("locator"):
                raise InconsistentReportError("evidence lacks source and locator")
    return {
        "mission_id": snapshot.mission_id,
        "objective": snapshot.objective,
        "state": snapshot.state,
        "findings": [
            {
                "finding_id": finding.finding_id,
                "text": finding.text,
                "evidence_ids": list(finding.evidence_ids),
            }
            for finding in snapshot.findings
        ],
        "evidence": snapshot.evidence,
        "verification_checks": [
            {
                "rule_id": check.rule_id,
                "required": check.required,
                "result": check.result,
                "reason": check.reason,
                "evidence_ids": list(check.evidence_ids),
            }
            for check in snapshot.checks
        ],
        "uncertainties": list(snapshot.uncertainties),
        "narrative": {"source_of_truth": False},
    }


def render_report(report: dict[str, object]) -> bytes:
    return canonical_json(report)
