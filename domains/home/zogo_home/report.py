"""Deterministic Home incident report projection."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .claims import DISCLAIMER_TEXT, SIMULATION_BANNER


class IncidentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_version: Literal[1] = 1
    incident_id: UUID
    as_of: datetime
    catalog_version: str = "home-rules-v1"
    simulated: Literal[True] = True
    simulation_banner: str = SIMULATION_BANNER
    disclaimer: str = DISCLAIMER_TEXT
    complete: bool = False
    incident: dict[str, object] = Field(default_factory=dict)
    readback_disclosure: str = (
        "A simulated readback verifies only simulated world state."
    )


def build_report(
    incident_id: UUID,
    as_of: datetime,
    *,
    complete: bool = False,
    incident: dict[str, object] | None = None,
) -> IncidentReport:
    return IncidentReport(
        incident_id=incident_id,
        as_of=as_of,
        complete=complete,
        simulated=True,
        incident={} if incident is None else incident,
    )


def render_report(report: IncidentReport) -> bytes:
    document = report.model_dump(mode="json")
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
