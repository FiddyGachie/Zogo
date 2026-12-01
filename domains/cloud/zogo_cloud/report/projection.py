"""Cloud risk report projection and canonical rendering."""

from __future__ import annotations

import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FindingWithoutEvidenceError(ValueError):
    pass


class RiskReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    as_of: str
    scope_statement: str
    scoring_version: str = "cloud-risk-v1"
    complete: bool
    items: list[dict[str, object]]
    limitations: list[str]


def build_risk_report(
    assessment_id: UUID,
    commit_sha: str,
    as_of: str,
    items: list[dict[str, object]],
    limitations: list[str],
    complete: bool = True,
) -> RiskReport:
    for item in items:
        evidence_ids = item.get("evidence_ids")
        if not evidence_ids:
            raise FindingWithoutEvidenceError(
                "Finding, edge, risk item or scenario without evidence"
            )
    return RiskReport(
        assessment_id=assessment_id,
        commit_sha=commit_sha,
        as_of=as_of,
        scope_statement=(
            "ZOGO Cloud imports scan files; no runtime telemetry or live scanner execution "
            f"is in scope. Pinned commit: {commit_sha}"
        ),
        complete=complete,
        items=items,
        limitations=sorted(set(limitations)),
    )


def render_risk_report(report: RiskReport) -> bytes:
    return json.dumps(
        report.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
