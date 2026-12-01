from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_acceptance_markers_registered_and_table_exists() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    table = json.loads((ROOT / "docs/evidence/acceptance-table.json").read_text(encoding="utf-8"))
    ids = table["acceptance_ids"]
    assert len(ids) == 26
    for marker in (
        "z001",
        "z002",
        "z003",
        "z004",
        "z005",
        "z006",
        "z007",
        "z008",
        "z009",
        "z010",
        "z011",
        "z012",
        "z013",
        "z014",
        "z015",
        "dod02",
        "injection",
    ):
        assert f'"{marker}:' in pyproject or f'"{marker}: ' in pyproject
