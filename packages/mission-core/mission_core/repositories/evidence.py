"""SQL repository for ``platform.evidence_item`` (Requirement 16).

Insert and read only. The table grants no UPDATE, and this class has no update or delete method,
so a stored row cannot change. Every statement is bound to the tenant and app of the repository.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text

from mission_core.repositories.mission_entities import MissionEntityRepository


@dataclass(frozen=True)
class EvidenceRow:
    """One stored Evidence_Item exactly as persisted."""

    evidence_id: UUID
    mission_id: UUID
    label: str
    source: str | None
    locator: str | None
    checksum: str | None
    content_ref: str | None
    collected_at: datetime
    observed_at: datetime | None
    fresh_until: datetime | None
    confidence: Decimal | None
    classification: str | None
    provenance: dict[str, Any]
    collector: str | None


_COLUMNS = (
    "evidence_id, mission_id, label, source, locator, checksum, content_ref, collected_at, "
    "observed_at, fresh_until, confidence, classification, provenance, collector"
)


def _to_row(raw: Any) -> EvidenceRow:
    provenance = raw.provenance
    if isinstance(provenance, str):
        provenance = json.loads(provenance)
    return EvidenceRow(
        evidence_id=raw.evidence_id,
        mission_id=raw.mission_id,
        label=raw.label,
        source=raw.source,
        locator=raw.locator,
        checksum=raw.checksum,
        content_ref=raw.content_ref,
        collected_at=raw.collected_at,
        observed_at=raw.observed_at,
        fresh_until=raw.fresh_until,
        confidence=raw.confidence,
        classification=raw.classification,
        provenance=dict(provenance or {}),
        collector=raw.collector,
    )


class SqlEvidenceRepository(MissionEntityRepository):
    def insert(self, row: EvidenceRow) -> None:
        self.session.execute(
            text(
                "INSERT INTO platform.evidence_item "
                "(evidence_id, tenant_id, app_id, mission_id, label, source, locator, checksum, "
                "content_ref, collected_at, observed_at, fresh_until, confidence, classification, "
                "provenance, collector) "
                "VALUES (:evidence_id, :tenant_id, :app_id, :mission_id, :label, :source, "
                ":locator, :checksum, :content_ref, :collected_at, :observed_at, :fresh_until, "
                ":confidence, :classification, CAST(:provenance AS json), :collector)"
            ),
            {
                "evidence_id": row.evidence_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
                "mission_id": row.mission_id,
                "label": row.label,
                "source": row.source,
                "locator": row.locator,
                "checksum": row.checksum,
                "content_ref": row.content_ref,
                "collected_at": row.collected_at,
                "observed_at": row.observed_at,
                "fresh_until": row.fresh_until,
                "confidence": row.confidence,
                "classification": row.classification,
                "provenance": json.dumps(row.provenance, sort_keys=True),
                "collector": row.collector,
            },
        )

    def get(self, mission_id: UUID, evidence_id: UUID) -> EvidenceRow | None:
        raw = self.session.execute(
            text(
                f"SELECT {_COLUMNS} FROM platform.evidence_item "  # noqa: S608 - fixed columns
                "WHERE evidence_id = :evidence_id AND mission_id = :mission_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id"
            ),
            {
                "evidence_id": evidence_id,
                "mission_id": mission_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
            },
        ).first()
        return None if raw is None else _to_row(raw)

    def list_for_mission(self, mission_id: UUID) -> list[EvidenceRow]:
        raws = self.session.execute(
            text(
                f"SELECT {_COLUMNS} FROM platform.evidence_item "  # noqa: S608 - fixed columns
                "WHERE mission_id = :mission_id AND tenant_id = :tenant_id "
                "AND app_id = :app_id ORDER BY collected_at, evidence_id"
            ),
            {"mission_id": mission_id, "tenant_id": self.tenant_id, "app_id": self.app_id},
        ).all()
        return [_to_row(raw) for raw in raws]

    def existing_ids(self, mission_id: UUID, evidence_ids: list[UUID]) -> set[UUID]:
        if not evidence_ids:
            return set()
        found: set[UUID] = set()
        for evidence_id in evidence_ids:
            if self.get(mission_id, evidence_id) is not None:
                found.add(evidence_id)
        return found

    def tool_invocation_status(self, mission_id: UUID, invocation_id: UUID) -> str | None:
        raw = self.session.execute(
            text(
                "SELECT status FROM platform.tool_invocation "
                "WHERE invocation_id = :invocation_id AND mission_id = :mission_id "
                "AND tenant_id = :tenant_id AND app_id = :app_id"
            ),
            {
                "invocation_id": invocation_id,
                "mission_id": mission_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
            },
        ).first()
        return None if raw is None else raw.status
