from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from scripts.zogo_release.evidence.junit import parse_junit
from scripts.zogo_release.gitutil import head_sha
from scripts.zogo_release.jsonio import write_json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--acceptance-id", required=True)
    parser.add_argument("--environment", default="local")
    parser.add_argument("--junit", required=True)
    parser.add_argument("--task")
    parser.add_argument("--companion")
    args = parser.parse_args()
    artifact = Path(args.junit)
    if not artifact.exists():
        print("EVIDENCE_MISSING_ARTIFACT")
        return 1
    try:
        counts = parse_junit(artifact)
    except ValueError as exc:
        print(f"EVIDENCE_TAMPERED {exc}")
        return 1
    if counts.executed == 0:
        print("EVIDENCE_ZERO_TESTS")
        return 1
    if counts.failed:
        print("EVIDENCE_FAILED_TESTS")
        return 1
    if counts.skipped:
        print("EVIDENCE_SKIPPED_TESTS")
        return 1

    run_id = uuid.uuid4().hex
    destination_dir = ROOT / "docs/evidence/artifacts" / args.acceptance_id
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"{run_id}{artifact.suffix}"
    shutil.copyfile(artifact, destination)
    sha = hashlib.sha256(destination.read_bytes()).hexdigest()
    entry_path = ROOT / "docs/evidence/acceptance" / f"{args.acceptance_id}.json"
    entry_path.parent.mkdir(parents=True, exist_ok=True)
    if entry_path.exists():
        try:
            entry = json.loads(entry_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            entry = {"acceptance_id": args.acceptance_id, "runs": []}
    else:
        entry = {"acceptance_id": args.acceptance_id, "runs": []}
    entry.setdefault("runs", []).append(
        {
            "run_id": run_id,
            "environment": args.environment,
            "result": "passed",
            "tested_commit_sha": head_sha(ROOT),
            "tests_executed": counts.executed,
            "tests_failed": counts.failed,
            "tests_skipped": counts.skipped,
            "artifact": {
                "path": destination.relative_to(ROOT).as_posix(),
                "sha256": sha,
            },
        }
    )
    write_json(entry_path, entry)
    print(f"EVIDENCE_RECORDED {args.acceptance_id} {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
