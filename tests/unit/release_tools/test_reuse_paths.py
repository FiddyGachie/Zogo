from __future__ import annotations

from scripts.zogo_release.reuse.paths import PathSets, classify


def test_status_desk_slug_and_app_id_substitution() -> None:
    sets = PathSets(
        core=("packages/",),
        allowed=("domains/{slug}/", "tests/unit/{app_id}/"),
        neutral=("README.md",),
    )
    assert (
        classify("domains/status-desk/zogo_status_desk/app.py", sets, "status_desk", "status-desk")
        == "allowed"
    )
    assert (
        classify("tests/unit/status_desk/test_app.py", sets, "status_desk", "status-desk")
        == "allowed"
    )


def test_mutation_paths() -> None:
    sets = PathSets(core=("packages/",), allowed=("domains/{slug}/",), neutral=("README.md",))
    assert classify("packages/contracts/README.md", sets, "status_desk", "status-desk") == "core"
    assert classify("notes.txt", sets, "status_desk", "status-desk") == "unclassified"
    assert (
        classify("migrations/versions/zzz_status_desk.py", sets, "status_desk", "status-desk")
        == "unclassified"
    )
