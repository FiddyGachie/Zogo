"""Mission proof-carrying report tests."""

from __future__ import annotations

import pytest
from mission_core.domain.models import FindingWithoutEvidenceError, InconsistentReportError
from mission_core.domain.report import ReportFinding, ReportSnapshot, build_report, render_report


def test_report_requires_evidence_for_findings() -> None:
    snapshot = ReportSnapshot(
        mission_id="mission",
        state="succeeded",
        objective="Investigate",
        findings=(ReportFinding("finding", "Observed issue", ("e1",)),),
        evidence={"e1": {"source": "tool://source", "locator": "L1-L2"}},
    )
    report = build_report(snapshot)
    assert report["narrative"] == {"source_of_truth": False}
    assert render_report(report) == render_report(build_report(snapshot))


def test_report_rejects_finding_without_evidence() -> None:
    snapshot = ReportSnapshot(
        mission_id="mission",
        state="failed",
        objective="Investigate",
        findings=(ReportFinding("finding", "Unsupported", ()),),
        evidence={},
    )
    with pytest.raises(FindingWithoutEvidenceError):
        build_report(snapshot)


def test_report_rejects_inconsistent_evidence() -> None:
    snapshot = ReportSnapshot(
        mission_id="mission",
        state="failed",
        objective="Investigate",
        findings=(ReportFinding("finding", "Unsupported", ("e1",)),),
        evidence={"e1": {"source": "", "locator": ""}},
    )
    with pytest.raises(InconsistentReportError):
        build_report(snapshot)
