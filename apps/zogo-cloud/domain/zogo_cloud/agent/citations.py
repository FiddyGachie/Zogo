"""Citation and identifier validation for model explanations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from ..forecast.claims import ClaimsGuard

CVE_PATTERN = re.compile(r"CVE-\d{4}-\d{4,7}")
GHSA_PATTERN = re.compile(r"GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}", re.IGNORECASE)
PYSEC_PATTERN = re.compile(r"PYSEC-\d{4}-\d+")
CWE_PATTERN = re.compile(r"CWE-\d+")


@dataclass(frozen=True)
class CitationOutcome:
    accepted: bool
    reason: str


class CitationValidator:
    def __init__(
        self,
        known_evidence_ids: set[UUID],
        known_risk_ids: set[UUID],
        source_ids: set[str],
        cwe_ids: set[str],
    ) -> None:
        self.known_evidence_ids = known_evidence_ids
        self.known_risk_ids = known_risk_ids
        self.source_ids = source_ids
        self.cwe_ids = cwe_ids
        self.claims = ClaimsGuard()

    def validate(self, output: object) -> CitationOutcome:
        summary = str(getattr(output, "summary", ""))
        text_parts = [summary]
        items = getattr(output, "items", ())
        for item in items:
            text_parts.append(str(getattr(item, "explanation", "")))
            risk_id = getattr(item, "risk_item_id", None)
            if not isinstance(risk_id, UUID) or risk_id not in self.known_risk_ids:
                return CitationOutcome(False, "unknown_risk_item_id")
            evidence_ids = getattr(item, "evidence_ids", ())
            if any(evidence_id not in self.known_evidence_ids for evidence_id in evidence_ids):
                return CitationOutcome(False, "foreign_evidence_id")
        text = "\n".join(text_parts)
        for pattern in (CVE_PATTERN, GHSA_PATTERN, PYSEC_PATTERN):
            for token in pattern.findall(text):
                if token.upper() not in {source.upper() for source in self.source_ids}:
                    return CitationOutcome(False, "invented_vulnerability_identifier")
        for token in CWE_PATTERN.findall(text):
            if token.upper() not in {value.upper() for value in self.cwe_ids}:
                return CitationOutcome(False, "invented_cwe_identifier")
        if self.claims.first_match(text) is not None:
            return CitationOutcome(False, "banned_claim")
        return CitationOutcome(True, "")
