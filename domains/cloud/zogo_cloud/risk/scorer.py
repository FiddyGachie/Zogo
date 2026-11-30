"""Transparent deterministic Cloud risk scoring."""

from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal

from ..models import quantize_decimal

D = Decimal
WEIGHTS = {"e": D("0.30"), "x": D("0.25"), "p": D("0.20"), "c": D("0.25")}


def quantize_factor(value: Decimal) -> Decimal:
    if value < 0 or value > 1:
        raise ValueError("factor_out_of_bounds")
    return quantize_decimal(value)


def risk_band(score: int) -> str:
    if score >= 85:
        return "critical"
    if score >= 65:
        return "high"
    if score >= 40:
        return "medium"
    if score >= 15:
        return "low"
    return "informational"


def score(
    e: Decimal,
    x: Decimal,
    p: Decimal,
    c: Decimal,
    k: Decimal,
    f: Decimal,
) -> tuple[Decimal, Decimal, int, str]:
    factors = tuple(quantize_factor(value) for value in (e, x, p, c, k, f))
    e, x, p, c, k, f = factors
    b = WEIGHTS["e"] * e + WEIGHTS["x"] * x + WEIGHTS["p"] * p + WEIGHTS["c"] * c
    q = D("0.50") + D("0.50") * k * f
    raw = D("100") * b * q + D("0.5")
    final = int(raw.to_integral_value(rounding=ROUND_FLOOR))
    if not 0 <= final <= 100:
        raise ValueError("score_out_of_bounds")
    return b, q, final, risk_band(final)


def factors_for_finding(
    exposure: Decimal,
    exploitability: Decimal,
    privilege: Decimal,
    criticality: Decimal,
    confidence: Decimal,
    freshness: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]:
    return tuple(
        quantize_factor(value)
        for value in (exposure, exploitability, privilege, criticality, confidence, freshness)
    )  # type: ignore[return-value]


def rank(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """Rank risk drafts deterministically and assign ranks without gaps."""

    def key(item: dict[str, object]) -> tuple[object, ...]:
        factors = item.get("factors", {})
        if not isinstance(factors, dict):
            factors = {}
        return (
            -int(item.get("score", 0)),
            -Decimal(str(factors.get("criticality", "0"))),
            -Decimal(str(factors.get("exploitability", "0"))),
            int(item.get("inferred_edge_count", 0)),
            str(item.get("stable_key", "")),
        )

    ranked = [dict(item) for item in sorted(items, key=key)]
    for rank_number, item in enumerate(ranked, start=1):
        item["rank"] = rank_number
    return ranked
