"""Static checks for CI's security-sensitive workflow shape."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

WORKFLOW_DIR = Path(__file__).resolve().parents[2] / ".github" / "workflows"
FULL_COMMIT = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")


def test_ci_workflow_has_required_jobs_and_no_docker() -> None:
    workflow_paths = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))

    assert workflow_paths
    jobs_seen: set[str] = set()
    for path in workflow_paths:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        jobs_seen.update(jobs)
        assert all("services" not in job for job in jobs.values())
        text = path.read_text(encoding="utf-8").lower()
        assert "docker://" not in text
        assert "docker compose" not in text
        for job in jobs.values():
            for step in job.get("steps", []):
                if "uses" in step:
                    assert FULL_COMMIT.fullmatch(step["uses"]), step["uses"]

    assert {"fresh-clone-setup", "quality", "scan"} <= jobs_seen


def test_scan_job_uploads_reports_for_at_least_30_days() -> None:
    path = WORKFLOW_DIR / "ci.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    scan_steps = workflow["jobs"]["scan"]["steps"]
    upload = next(step for step in scan_steps if "upload-artifact" in step.get("uses", ""))

    assert int(upload["with"]["retention-days"]) >= 30


def test_quality_job_runs_accessibility_and_frontend_isolation_checks() -> None:
    path = WORKFLOW_DIR / "ci.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    quality_steps = workflow["jobs"]["quality"]["steps"]
    commands = "\n".join(step.get("run", "") for step in quality_steps)

    assert "playwright install --with-deps chromium" in commands
    assert "pnpm test:e2e" in commands
    assert "pnpm check:isolation -- zogo-cloud zogo-home" in commands


def test_precommit_uses_the_shared_secret_scanner() -> None:
    root = WORKFLOW_DIR.parents[1]
    precommit = (root / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    scanner_config = (root / ".secret-scanner.json").read_text(encoding="utf-8")

    assert "uv run python scripts/secret_scan.py" in precommit
    assert "zogo-secret-scan" in precommit
    assert ".secret-scanner.json" in precommit
    assert scanner_config
