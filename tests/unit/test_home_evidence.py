from __future__ import annotations

from pathlib import Path

from zogo_home.claims import BANNED_PATTERNS, DISCLAIMER_TEXT, SIMULATION_BANNER, first_match
from zogo_home.limitations import derive_limitations, select_actions
from zogo_home.manifest import get_app_definition

ROOT = Path(__file__).resolve().parents[2]


def test_home_manifest_resolves_all_modules() -> None:
    definition = get_app_definition()
    assert definition.manifest["app_id"] == "home"
    assert set(definition.modules) == {
        "home_routes",
        "home_tools",
        "home_mission_types",
        "home_agents",
        "home_verifiers",
        "home_policies",
        "home_simulator",
    }


def test_home_honesty_constants_and_gate() -> None:
    assert first_match(SIMULATION_BANNER) is None
    assert first_match(DISCLAIMER_TEXT) is None
    assert "No physical device is operated." in SIMULATION_BANNER
    gate = ROOT / "docs" / "HOME-REAL-DEVICE-GATE.md"
    assert gate.is_file()
    text = gate.read_text(encoding="utf-8")
    assert "No real device provider is enabled" in text
    assert "no real device" not in text.lower() or "None" in text
    assert len(BANNED_PATTERNS) >= 11


def test_limitations_and_actions_are_deterministic_from_incident_facts() -> None:
    limitations = derive_limitations(
        freshness_states=("stale", "offline"),
        ambiguity_codes=("single_signal",),
        simulated=True,
        no_actuator_available=True,
    )
    codes = [item.code for item in limitations]
    assert codes.count("not_certified_safety_system") == 1
    assert {"simulated_data", "sensor_stale", "sensor_offline", "single_signal"} <= set(codes)
    assert "reading_quality_degraded" not in codes
    actions = select_actions("water_leak", "ambiguous")
    assert [action.action_id for action in actions] == ["REC-A1", "REC-W1"]
    assert actions[0].text == (
        "Check the Sensor and its Zone in person before relying on this assessment."
    )
