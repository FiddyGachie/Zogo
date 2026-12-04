"""Boundary checks H1-H10 of the home-safety spec (Requirements 1.2 to 1.10, 1.15).

Each rule has one failing and one passing fixture under
``tests/fixtures/boundaries/home/``. The fixtures are placed into a synthetic
mini-workspace and the matching ``check_home_hN`` function of
``scripts/validate_workspace.py`` is executed against it.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from uuid import UUID

from zogo_home.claims import DISCLAIMER_TEXT, SIMULATION_BANNER, first_match
from zogo_home.containment import (
    DeviceSnapshot,
    IncidentSnapshot,
    containment_precondition,
)
from zogo_home.models import (
    DeviceType,
    HazardType,
    Quality,
    ReadingSource,
    SensorReading,
    SensorType,
    Severity,
)
from zogo_home.tools import HOME_READ_TOOL_NAMES, HOME_TOOL_NAMES

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "validate_workspace.py"
FIXTURES = REPO / "tests" / "fixtures" / "boundaries" / "home"


def _load_validator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vw_home_boundaries", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vw = _load_validator()


def _scaffold(tmp_path: Path) -> Path:
    """A minimal Home workspace that satisfies every rule H1-H10."""
    root = tmp_path / "ws"
    home = root / "apps" / "zogo-home" / "domain" / "zogo_home"
    home.mkdir(parents=True)
    (home / "clock.py").write_text(
        "class SystemClock:\n    def now(self):\n        return 0\n", encoding="utf-8"
    )
    (home / "prng.py").write_text("def derive_noise(*args):\n    return 0\n", encoding="utf-8")
    (home / "routes.py").write_text(
        "from fastapi import APIRouter\n\nrouter = APIRouter()\n", encoding="utf-8"
    )
    (home / "banned_phrases.json").write_text(
        (REPO / "apps/zogo-home/domain/zogo_home/banned_phrases.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    shutil.copy(
        REPO / "apps/zogo-home/domain/zogo_home/tool_catalog.json",
        home / "tool_catalog.json",
    )
    (root / "apps" / "zogo-home" / "domain" / "scenarios").mkdir(parents=True, exist_ok=True)
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "scripts" / "home_core_allowlist.txt").write_text(
        "skeleton/migrations/versions/home_safety_0001.py\n", encoding="utf-8"
    )
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "HOME-REAL-DEVICE-GATE.md").write_text(
        "Real-device use requires an approved safety review.\n", encoding="utf-8"
    )
    (root / "README.md").write_text("# T\n\nZOGO Home is a demonstration.\n", encoding="utf-8")
    (root / "tests" / "fixtures" / "home").mkdir(parents=True)
    (root / "apps" / "zogo-home" / "web" / "src").mkdir(parents=True)
    for directory in ("skeleton/packages/lib", "skeleton/worker", "skeleton/api"):
        (root / directory).mkdir(parents=True)
    return root


def _place(root: Path, fixture: str, target: str) -> None:
    destination = root / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / fixture, destination)


# --- H1 ---------------------------------------------------------------------


def test_h1_fails_on_core_import_of_home_domain(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h1_fail.py", "skeleton/packages/lib/mod.py")
    errors = vw.check_home_h1(root)
    assert errors and "[H1]" in errors[0] and "skeleton/packages/lib/mod.py" in errors[0]


def test_h1_fails_without_exception_for_app_modules(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h1_fail.py", "skeleton/api/app_modules.py")
    errors = vw.check_home_h1(root)
    assert errors and "skeleton/api/app_modules.py" in errors[0]
    assert "no exception" in errors[0] or "entry point" in errors[0]


def test_h1_passes_without_home_import(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h1_pass.py", "skeleton/packages/lib/mod.py")
    assert vw.check_home_h1(root) == []


# --- H2 ---------------------------------------------------------------------


def test_h2_fails_on_home_identifier_in_core(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h2_fail.py", "skeleton/worker/purge.py")
    errors = vw.check_home_h2(root)
    assert errors and "[H2]" in errors[0] and "skeleton/worker/purge.py" in errors[0]
    assert "app_home" in errors[0]


def test_h2_passes_with_platform_identifier(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h2_pass.py", "skeleton/worker/purge.py")
    assert vw.check_home_h2(root) == []


def test_h2_rejects_non_migration_allowlist_entries(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "scripts" / "home_core_allowlist.txt").write_text(
        "skeleton/packages/platform_core/keep.py\n", encoding="utf-8"
    )
    errors = vw.check_home_h2(root)
    assert errors and "invalid path" in errors[0]


# --- H3 ---------------------------------------------------------------------


def test_h3_fails_on_cloud_import_in_home_domain(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h3_fail.py", "apps/zogo-home/domain/zogo_home/bad.py")
    errors = vw.check_home_h3(root)
    assert errors and "[H3]" in errors[0] and "apps/zogo-home/domain/zogo_home/bad.py" in errors[0]


def test_h3_fails_on_cloud_frontend_import(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h3_frontend_fail.ts", "apps/zogo-home/web/src/app.ts")
    errors = vw.check_home_h3(root)
    assert errors and "[H3]" in errors[0] and "apps/zogo-home/web/src/app.ts" in errors[0]


def test_h3_passes_with_permitted_imports(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h3_pass.py", "apps/zogo-home/domain/zogo_home/service.py")
    _place(root, "h3_frontend_pass.ts", "apps/zogo-home/web/src/app.ts")
    assert vw.check_home_h3(root) == []


# --- H4 ---------------------------------------------------------------------


def test_h4_fails_on_ambient_clock_call(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h4_fail.py", "apps/zogo-home/domain/zogo_home/service.py")
    errors = vw.check_home_h4(root)
    assert errors and "[H4]" in errors[0]
    assert "apps/zogo-home/domain/zogo_home/service.py" in errors[0]
    assert "time.time" in errors[0]


def test_h4_passes_with_injected_clock(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h4_pass.py", "apps/zogo-home/domain/zogo_home/service.py")
    assert vw.check_home_h4(root) == []


# --- H5 ---------------------------------------------------------------------


def test_h5_fails_on_eval(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h5_fail.py", "apps/zogo-home/domain/zogo_home/service.py")
    errors = vw.check_home_h5(root)
    assert errors and "[H5]" in errors[0]
    assert "apps/zogo-home/domain/zogo_home/service.py" in errors[0]
    assert "eval" in errors[0]


def test_h5_passes_without_dynamic_calls(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h5_pass.py", "apps/zogo-home/domain/zogo_home/service.py")
    assert vw.check_home_h5(root) == []


# --- H6 ---------------------------------------------------------------------


def test_h6_fails_on_forbidden_tool_sensitivity(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h6_fail.json", "apps/zogo-home/domain/zogo_home/tool_catalog.json")
    errors = vw.check_home_h6(root)
    assert errors
    assert any("forbidden Sensitivity 'write'" in error for error in errors)
    assert any("home_valve_close must be approval_mandatory" in error for error in errors)
    assert any("home_valve_close must declare db_writing" in error for error in errors)


def test_h6_passes_on_catalog(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h6_pass.json", "apps/zogo-home/domain/zogo_home/tool_catalog.json")
    assert vw.check_home_h6(root) == []


def test_h6_fails_on_invalid_tool_name(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    catalog = root / "apps/zogo-home/domain/zogo_home/tool_catalog.json"
    catalog.write_text(
        '{"catalog_version": 1, "tools": [{"name": "home tool!", "sensitivity": "read",'
        ' "idempotent_safe": true, "approval_mandatory": false, "db_writing": false,'
        ' "db_writing_schema": null}]}',
        encoding="utf-8",
    )
    errors = vw.check_home_h6(root)
    assert any("violates" in error for error in errors)


# --- H7 ---------------------------------------------------------------------


def test_h7_fails_on_route_database_import(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h7_fail.py", "apps/zogo-home/domain/zogo_home/routes.py")
    errors = vw.check_home_h7(root)
    assert errors and "[H7]" in errors[0]
    assert "apps/zogo-home/domain/zogo_home/routes.py" in errors[0]


def test_h7_fails_on_route_module_database_import(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h7_fail.py", "apps/zogo-home/domain/zogo_home/routes/readings.py")
    errors = vw.check_home_h7(root)
    assert errors and "apps/zogo-home/domain/zogo_home/routes/readings.py" in errors[0]


def test_h7_passes_with_clean_routes(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h7_pass.py", "apps/zogo-home/domain/zogo_home/routes.py")
    assert vw.check_home_h7(root) == []


# --- H8 ---------------------------------------------------------------------


def test_h8_fails_on_extra_actuation_tool(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h8_fail.json", "apps/zogo-home/domain/zogo_home/tool_catalog.json")
    errors = vw.check_home_h8(root)
    assert any("unexpected Home Tool 'home_valve_reopen'" in error for error in errors)
    assert any("forbidden action" in error for error in errors)


def test_h8_fails_on_missing_tool(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    catalog = root / "apps/zogo-home/domain/zogo_home/tool_catalog.json"
    data = json.loads(catalog.read_text(encoding="utf-8"))
    data["tools"] = [t for t in data["tools"] if t["name"] != "home_valve_close"]
    catalog.write_text(json.dumps(data), encoding="utf-8")
    errors = vw.check_home_h8(root)
    assert any("required Home Tool 'home_valve_close' is missing" in error for error in errors)


def test_h8_fails_on_actuation_route(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "apps/zogo-home/domain/zogo_home/routes.py").write_text(
        "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\n"
        '@router.post("/home/valve/reopen")\nasync def reopen_valve():\n    return {}\n',
        encoding="utf-8",
    )
    errors = vw.check_home_h8(root)
    assert any("declares a forbidden action" in error for error in errors)


def test_h8_passes_on_catalog(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h8_pass.json", "apps/zogo-home/domain/zogo_home/tool_catalog.json")
    assert vw.check_home_h8(root) == []


# --- H9 ---------------------------------------------------------------------


def test_h9_fails_on_personal_data_fixture(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h9_fail.json", "tests/fixtures/home/occupant.json")
    errors = vw.check_home_h9(root)
    assert errors and "[H9]" in errors[0]
    assert "tests/fixtures/home/occupant.json" in errors[0]
    assert "email" in errors[0]


def test_h9_fails_on_telephone_fixture(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "tests/fixtures/home/occupant.json").write_text(
        '{"label": "Occupant A 5551234567"}', encoding="utf-8"
    )
    errors = vw.check_home_h9(root)
    assert any("telephone" in error for error in errors)


def test_h9_fails_on_missing_gate_document(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "docs" / "HOME-REAL-DEVICE-GATE.md").unlink()
    errors = vw.check_home_h9(root)
    assert any("HOME-REAL-DEVICE-GATE.md" in error for error in errors)


def test_h9_fails_on_missing_readme_disclaimer(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "README.md").write_text("# T\n", encoding="utf-8")
    errors = vw.check_home_h9(root)
    assert any("Disclaimer_Text" in error for error in errors)


def test_h9_passes_with_synthetic_fixture(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h9_pass.json", "tests/fixtures/home/occupant.json")
    assert vw.check_home_h9(root) == []


# --- H10 --------------------------------------------------------------------


def test_h10_fails_on_banned_claim(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h10_fail.md", "docs/demo-claims.md")
    errors = vw.check_home_h10(root)
    assert errors and "[H10]" in errors[0] and "docs/demo-claims.md" in errors[0]


def test_h10_allows_disclaimer_constant(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    (root / "docs" / "disclaimer.md").write_text(DISCLAIMER_TEXT + "\n", encoding="utf-8")
    (root / "docs" / "banner.md").write_text(SIMULATION_BANNER + "\n", encoding="utf-8")
    assert vw.check_home_h10(root) == []


def test_h10_passes_on_clean_doc(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h10_pass.md", "docs/demo-notes.md")
    assert vw.check_home_h10(root) == []


# --- aggregation ------------------------------------------------------------


def test_aggregated_home_boundaries_report_rule_and_path(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    _place(root, "h1_fail.py", "skeleton/packages/lib/mod.py")
    errors = vw.check_home_boundaries(root)
    assert any("[H1]" in error and "skeleton/packages/lib/mod.py" in error for error in errors)


def test_clean_satisfies_all_home_boundaries(tmp_path: Path) -> None:
    root = _scaffold(tmp_path)
    assert vw.check_home_boundaries(root) == []


# --- existing domain-level assertions (kept from task 1.1/1.3) --------------


def test_home_tool_names_and_simulation_labels() -> None:
    assert len(HOME_TOOL_NAMES) == 7
    assert len(HOME_READ_TOOL_NAMES) == 6
    assert "home_valve_close" in HOME_TOOL_NAMES
    assert first_match(SIMULATION_BANNER) is None
    assert first_match(DISCLAIMER_TEXT) is None


def test_home_precondition_scope() -> None:
    device = DeviceSnapshot(
        device_id=UUID(int=1),
        device_type=DeviceType.WATER_SHUTOFF_VALVE,
        status="active",
        zone_ids=frozenset({"basement"}),
        capabilities=frozenset({"close_valve"}),
        online=True,
    )
    incident = IncidentSnapshot(
        incident_id=UUID(int=2),
        hazard_type=HazardType.WATER_LEAK,
        severity=Severity.HIGH,
        zone_id="basement",
        status="open",
    )
    assert (
        containment_precondition(
            device,
            incident,
            SensorReading(
                event_id=UUID(int=3),
                sensor_id=UUID(int=4),
                sensor_ref="valve",
                sensor_type=SensorType.VALVE_POSITION,
                observed_at=datetime(2025, 1, 1, tzinfo=UTC),
                value=Decimal("0"),
                unit="bool",
                quality=Quality.GOOD,
                source=ReadingSource.SIMULATOR,
                simulated=True,
                checksum="0" * 64,
            ),
            datetime(2025, 1, 1, tzinfo=UTC),
        )
        is None
    )
