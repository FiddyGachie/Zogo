"""Fixed, deterministic Home limitations and recommended actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from .claims import DISCLAIMER_TEXT, SIMULATION_BANNER

Simulation_Banner: Final = SIMULATION_BANNER
Disclaimer_Text: Final = DISCLAIMER_TEXT


@dataclass(frozen=True)
class Limitation:
    code: str
    text: str


LIMITATIONS: Final[dict[str, Limitation]] = {
    "not_certified_safety_system": Limitation(
        "not_certified_safety_system",
        Disclaimer_Text,
    ),
    "simulated_data": Limitation(
        "simulated_data",
        "This incident and its readings are produced by a simulator.",
    ),
    "sensor_stale": Limitation(
        "sensor_stale",
        "A sensor that supplied incident evidence is stale.",
    ),
    "sensor_offline": Limitation(
        "sensor_offline",
        "A sensor that supplied incident evidence is offline.",
    ),
    "reading_quality_degraded": Limitation(
        "reading_quality_degraded",
        "A relevant reading has degraded quality.",
    ),
    "single_signal": Limitation(
        "single_signal",
        "This incident is based on a single signal.",
    ),
    "conflicting_signals": Limitation(
        "conflicting_signals",
        "Signals for this incident conflict.",
    ),
    "correlated_sensor_stale": Limitation(
        "correlated_sensor_stale",
        "A correlated sensor is stale.",
    ),
    "no_actuator_available": Limitation(
        "no_actuator_available",
        "No active, online simulated shutoff valve is available for this incident.",
    ),
    "explanation_unavailable": Limitation(
        "explanation_unavailable",
        "An explanation could not be validated and is unavailable.",
    ),
}


def derive_limitations(
    *,
    freshness_states: tuple[str, ...] = (),
    ambiguity_codes: tuple[str, ...] = (),
    simulated: bool = True,
    degraded: bool = False,
    no_actuator_available: bool = False,
    explanation_unavailable: bool = False,
) -> tuple[Limitation, ...]:
    codes = ["not_certified_safety_system"]
    if simulated:
        codes.append("simulated_data")
    if "stale" in freshness_states:
        codes.append("sensor_stale")
    if "offline" in freshness_states:
        codes.append("sensor_offline")
    codes.extend(
        code
        for code in ("single_signal", "conflicting_signals", "correlated_sensor_stale")
        if code in ambiguity_codes
    )
    if degraded:
        codes.append("reading_quality_degraded")
    if no_actuator_available:
        codes.append("no_actuator_available")
    if explanation_unavailable:
        codes.append("explanation_unavailable")
    return tuple(LIMITATIONS[code] for code in codes)


@dataclass(frozen=True)
class RecommendedAction:
    action_id: str
    text: str


RECOMMENDED_ACTIONS: Final[dict[str, RecommendedAction]] = {
    "water_leak": RecommendedAction(
        "REC-W1",
        "Close the water shutoff valve of the affected Zone. "
        "A simulated closure is available when a simulated valve serves the Zone.",
    ),
    "gas_leak": RecommendedAction(
        "REC-G1",
        "Close the gas shutoff valve of the affected Zone. "
        "A simulated closure is available when a simulated valve serves the Zone.",
    ),
    "fire_smoke": RecommendedAction(
        "REC-F1",
        "Leave the building and contact emergency services. "
        "ZOGO Home cannot contact emergency services.",
    ),
}

AMBIGUOUS_ACTION = RecommendedAction(
    "REC-A1",
    "Check the Sensor and its Zone in person before relying on this assessment.",
)

ASSUMPTIONS: Final[tuple[dict[str, str], ...]] = (
    {"code": "HA-01", "text": "The configured Zone of a Sensor matches its physical location."},
    {
        "code": "HA-02",
        "text": "A valve position Reading reflects the state of the valve it belongs to.",
    },
    {
        "code": "HA-03",
        "text": "The flow Sensor of a Zone measures the flow that passes through the valve of that Zone.",  # noqa: E501
    },
)


def select_actions(hazard_type: str, assessment_basis: str) -> tuple[RecommendedAction, ...]:
    action = RECOMMENDED_ACTIONS[hazard_type]
    selected = [action]
    if assessment_basis == "ambiguous":
        selected.append(AMBIGUOUS_ACTION)
    return tuple(sorted(selected, key=lambda item: item.action_id))
