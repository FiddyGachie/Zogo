"""Mission route and app-header static tests."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTE = ROOT / "skeleton" / "api" / "zogo_api" / "routes" / "missions.py"


def test_mission_routes_define_create_read_cancel_reconcile_and_events() -> None:
    text = ROUTE.read_text(encoding="utf-8")
    for route in (
        '@router.post("/missions"',
        '@router.get("/missions/{mission_id}"',
        '@router.post("/missions/{mission_id}/cancel"',
        '@router.post("/missions/{mission_id}/reconcile"',
        '@router.post("/approvals/{approval_id}/decision"',
    ):
        assert route in text


def test_mission_route_uses_app_header_and_replay_header() -> None:
    text = ROUTE.read_text(encoding="utf-8")
    dependencies = (ROOT / "skeleton" / "api" / "zogo_api" / "dependencies.py").read_text(
        encoding="utf-8"
    )
    assert "require_app" in text
    assert 'APP_HEADER: Final = "X-Zogo-App"' in dependencies
    assert "Idempotent-Replay" in text
