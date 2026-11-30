"""Deterministic incident assessment projections and resolution helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import IncidentDraft


@dataclass(frozen=True)
class IncidentChange:
    incident_id: str | None
    action: str
    draft: IncidentDraft


def decide_incident_changes(
    drafts: tuple[IncidentDraft, ...],
    open_incidents: tuple[object, ...],
    now: datetime,
    cooldown_seconds: int = 300,
) -> tuple[IncidentChange, ...]:
    changes: list[IncidentChange] = []
    open_keys = {
        (
            str(getattr(item, "household_id", "")),
            str(getattr(item, "zone_id", "")),
            getattr(item, "hazard_type", None),
        ): item
        for item in open_incidents
    }
    for draft in drafts:
        key = ("", draft.zone_id, draft.hazard_type)
        existing = open_keys.get(key)
        if existing is not None:
            severity = getattr(existing, "severity", draft.severity)
            changes.append(IncidentChange(
                incident_id=str(getattr(existing, "incident_id", "")) or None,
                action="update",
                draft=draft,
            ))
        else:
            changes.append(IncidentChange(None, "open", draft))
    return tuple(changes)


def resolution_allowed(
    current_status: str,
    containment_status: str,
) -> str | None:
    if current_status not in {"open", "acknowledged"}:
        return "incident_not_open"
    if containment_status in {"awaiting_approval", "executing", "verifying"}:
        return "containment_in_progress"
    return None
