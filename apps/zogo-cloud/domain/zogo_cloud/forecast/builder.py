"""Deterministic ordinal forecast scenario builder."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

PROBABILISTIC_LABEL = (
    "Probabilistic risk scenario. This is not a prediction that a breach will occur."
)


@dataclass(frozen=True)
class ForecastDraft:
    path_id: UUID
    rank: int
    title: str
    time_horizon_days: int
    likelihood_band: str
    confidence: Decimal
    confidence_label: str
    evidence_ids: tuple[UUID, ...]
    assumptions: tuple[str, ...]
    recommended_controls: tuple[dict[str, object], ...]
    probabilistic_label: str


def likelihood_band(score: int) -> str:
    if score >= 65:
        return "elevated"
    if score >= 40:
        return "moderate"
    return "low"


def confidence_label(confidence: Decimal) -> str:
    if confidence >= Decimal("0.8000"):
        return "high"
    if confidence >= Decimal("0.5000"):
        return "medium"
    return "low"


def build_scenarios(
    ranked_path_items: list[dict[str, object]],
    max_items: int = 10,
    horizon_days: int = 30,
) -> list[ForecastDraft]:
    if horizon_days not in {7, 30, 90}:
        raise ValueError("unsupported_forecast_horizon")
    scenarios: list[ForecastDraft] = []
    for rank, item in enumerate(ranked_path_items[:max_items], start=1):
        score = int(item["score"])
        if score < 40:
            continue
        confidence = Decimal(str(item.get("confidence", "0.8000"))).quantize(Decimal("0.0001"))
        evidence_ids = tuple(item["evidence_ids"]) if item.get("evidence_ids") else ()
        if not evidence_ids:
            continue
        path_id = item["path_id"]
        if not isinstance(path_id, UUID):
            continue
        scenarios.append(
            ForecastDraft(
                path_id=path_id,
                rank=rank,
                title=f"Risk scenario for path {rank}",
                time_horizon_days=horizon_days,
                likelihood_band=likelihood_band(score),
                confidence=confidence,
                confidence_label=confidence_label(confidence),
                evidence_ids=evidence_ids,
                assumptions=("The listed attack-path assumptions remain valid.",),
                recommended_controls=(
                    {"control_id": "CTRL-01", "finding_ids": list(item.get("finding_ids", []))},
                ),
                probabilistic_label=PROBABILISTIC_LABEL,
            )
        )
    return scenarios
