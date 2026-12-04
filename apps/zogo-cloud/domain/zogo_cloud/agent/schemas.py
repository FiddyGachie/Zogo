"""Strict Cloud investigator input and output schemas."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CloudInvestigationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: UUID
    risk_items: list[dict[str, object]] = Field(max_length=50)


class InvestigationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    risk_item_id: UUID
    explanation: str = Field(min_length=1, max_length=1500)
    evidence_ids: list[UUID] = Field(min_length=1, max_length=20)


class CloudInvestigationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=2000)
    items: list[InvestigationItem] = Field(max_length=50)
    uncertainties: list[str] = Field(default_factory=list, max_length=20)
