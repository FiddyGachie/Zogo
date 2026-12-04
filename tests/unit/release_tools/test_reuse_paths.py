from __future__ import annotations

from scripts.zogo_release.reuse.paths import PathSets, classify


def test_status_desk_slug_and_app_id_substitution() -> None:
    sets = PathSets(
        core=("skeleton/packages/",),
        allowed=("apps/{slug}/", "tests/unit/{app_id}/"),
        neutral=("README.md",),
    )
    assert (
        classify(
            "apps/status-desk/domain/zogo_status_desk/app.py", sets, "status_desk", "status-desk"
        )
        == "allowed"
    )
    assert (
        classify("tests/unit/status_desk/test_app.py", sets, "status_desk", "status-desk")
        == "allowed"
    )


def test_mutation_paths() -> None:
    sets = PathSets(core=("skeleton/packages/",), allowed=("apps/{slug}/",), neutral=("README.md",))
    readme = "skeleton/packages/contracts/README.md"
    assert classify(readme, sets, "status_desk", "status-desk") == "core"
    assert classify("notes.txt", sets, "status_desk", "status-desk") == "unclassified"
    assert (
        classify(
            "skeleton/migrations/versions/zzz_status_desk.py", sets, "status_desk", "status-desk"
        )
        == "unclassified"
    )
