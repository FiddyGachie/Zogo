from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )


def test_reuse_guard_mutations(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    (tmp_path / "scripts/new_app.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    shutil.copytree(ROOT / "docs", tmp_path / "docs")
    (tmp_path / "skeleton/packages/contracts").mkdir(parents=True)
    (tmp_path / "skeleton/packages/contracts/README.md").write_text("base\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "baseline")
    baseline = _git(tmp_path, "rev-parse", "HEAD").stdout.strip()
    proof = tmp_path.parent / f"{tmp_path.name}-proof.json"
    proof.write_text(
        (
            '{"app_id":"status_desk","baselines":[{"sha":"'
            + baseline
            + '","date":"2026-11-24","reason":"Recorded baseline for the reuse guard mutation test","category":"initial"}],'  # noqa: E501
            '"guard_runs":[],"changed_file_count":0}\n'
        ),
        encoding="utf-8",
    )

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "uv",
                "run",
                "python",
                str(ROOT / "scripts/check_reuse_boundary.py"),
                "--app",
                "status_desk",
                "--baseline-sha",
                baseline,
                "--proof-file",
                str(proof),
                "--repo",
                str(tmp_path),
                "--report",
                str(tmp_path.parent / f"{tmp_path.name}-reuse-guard.json"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    readme = tmp_path / "skeleton/packages/contracts/README.md"
    readme.write_text("base\nchanged\n", encoding="utf-8")
    result = run()
    assert result.returncode == 1
    assert "CORE_EDIT" in result.stdout
    readme.write_text("base\n", encoding="utf-8")
    assert run().returncode == 0

    (tmp_path / "notes.txt").write_text("note", encoding="utf-8")
    result = run()
    assert result.returncode == 1
    assert "UNCLASSIFIED" in result.stdout
