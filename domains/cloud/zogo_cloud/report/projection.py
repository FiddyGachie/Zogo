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


def local_checkout_evidence_source(full_name: str, commit_sha: str) -> str:
    """Evidence_Item ``source`` of a ``local_checkout`` assessment (R30.9)."""
    return f"git:local_checkout:{full_name}@{commit_sha}"


def local_checkout_scope_statement(commit_sha: str, working_tree_dirty: bool | None) -> str:
    """Scope statement naming the provider, the short commit and the dirty value (R30.13)."""
    dirty = "unknown" if working_tree_dirty is None else str(working_tree_dirty).lower()
    return (
        "ZOGO Cloud read the local working copy (provider local_checkout) at commit "
        f"{commit_sha[:12]}; working_tree_dirty: {dirty}. The files read can differ from that "
        "commit when the working tree is dirty or its state is unknown. No runtime telemetry "
        "or live scanner execution is in scope."
    )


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
