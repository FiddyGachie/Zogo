"""Deterministic rule evaluation and stable finding identifiers."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from ..models import finding_id, stable_key
from .catalog import RULES

__all__ = ["FindingDraft", "evaluate_rules", "finding_id", "stable_key"]


@dataclass(frozen=True)
class FindingDraft:
    rule_id: str
    finding_type: str
    severity: str
    title: str
    locator_key: str
    evidence_ids: tuple[UUID, ...]
    stable_key: str


def evaluate_rules(
    secret_hits: Iterable[object],
    workflow_rules: Iterable[tuple[str, str, UUID]] = (),
    scan_findings: Iterable[tuple[str, str, str, UUID, str]] = (),
    *,
    repository_id: UUID,
) -> list[FindingDraft]:
    drafts: dict[tuple[str, str], FindingDraft] = {}

    for hit in secret_hits:
        rule_id = str(getattr(hit, "rule_id", ""))
        if rule_id not in RULES:
            continue
        rule = RULES[rule_id]
        locator_key = f"{getattr(hit, 'path', 'unknown')}#{getattr(hit, 'line', 1)}"
        evidence_id = getattr(hit, "evidence_id", None)
        evidence = evidence_id if isinstance(evidence_id, UUID) else None
        if evidence is None:
            continue
        key = stable_key(repository_id, rule.finding_type, rule_id, locator_key)
        drafts[(rule_id, locator_key)] = FindingDraft(
            rule_id,
            rule.finding_type,
            rule.severity,
            rule.title,
            locator_key,
            (evidence,),
            key,
        )

    for rule_id, locator_key, evidence_id in workflow_rules:
        if rule_id not in RULES:
            continue
        rule = RULES[rule_id]
        key = stable_key(repository_id, rule.finding_type, rule_id, locator_key)
        drafts[(rule_id, locator_key)] = FindingDraft(
            rule_id,
            rule.finding_type,
            rule.severity,
            rule.title,
            locator_key,
            (evidence_id,),
            key,
        )

    for finding_type, rule_id, locator_key, evidence_id, severity in scan_findings:
        rule = RULES.get(
            rule_id,
            RULES["DEP-01"] if finding_type == "vulnerable_dependency" else RULES["CODE-01"],
        )
        effective_severity = (
            severity
            if severity in {"critical", "high", "medium", "low", "none", "unknown"}
            else rule.severity
        )
        key = stable_key(repository_id, finding_type, rule_id, locator_key)
        drafts[(rule_id, locator_key)] = FindingDraft(
            rule_id,
            finding_type,
            effective_severity,
            rule.title,
            locator_key,
            (evidence_id,),
            key,
        )

    return [drafts[key] for key in sorted(drafts, key=lambda item: (item[0], item[1]))]
