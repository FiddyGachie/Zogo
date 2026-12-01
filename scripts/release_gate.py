from __future__ import annotations

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.evidence.schema import validate
from scripts.zogo_release.gitutil import cat_file_exists, diff_name_only, head_sha
from scripts.zogo_release.jsonio import write_json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", default="docs/evidence/acceptance")
    parser.add_argument("--matrix", default="docs/ACCEPTANCE-MATRIX.md")
    parser.add_argument("--report", default="build/release-gate-report.json")
    args = parser.parse_args()
    evidence_dir = (
        ROOT / args.evidence_dir
        if not Path(args.evidence_dir).is_absolute()
        else Path(args.evidence_dir)
    )
    table = ROOT / "docs/evidence/acceptance-table.json"
    if table.exists():
        try:
            ids = json.loads(table.read_text(encoding="utf-8")).get("acceptance_ids", [])
        except json.JSONDecodeError:
            ids = []
    else:
        ids = []
    if not ids:
        ids = [f"Z-{number:03d}" for number in range(1, 16)] + [
            f"DOD-{number:02d}" for number in range(1, 12)
        ]

    rows: list[dict[str, object]] = []
    gate_exit = 0
    neutral = {
        "README.md",
        "TASKS.md",
        "docs/evidence/",
        "docs/hosting-matrix.md",
        "docs/compatibility.md",
        "docs/ci-action-pins.md",
        "docs/DEPLOYMENT.md",
        "docs/runbooks/",
        "docs/security/",
        "docs/claims/",
        "docs/deployment/cloud.md",
        "docs/deployment/home.md",
    }
    head = head_sha(ROOT)
    for acceptance_id in ids:
        entry_path = evidence_dir / f"{acceptance_id}.json"
        status = "missing"
        messages: list[str] = []
        runs_checked = 0
        if not entry_path.exists():
            messages.append(f"MISSING {acceptance_id}")
        else:
            try:
                entry = json.loads(entry_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                print(f"EVIDENCE_ENTRY_ERROR {entry_path}: malformed JSON")
                gate_exit = 2
                status = "tampered"
                entry = {}
            schema_errors = validate(entry, "evidence-entry")
            if schema_errors:
                print(f"EVIDENCE_ENTRY_ERROR {entry_path}: {schema_errors[0]}")
                gate_exit = 2
                status = "tampered"
            else:
                runs = entry.get("runs", [])
                runs_checked = len(runs)
                passed = False
                for run in runs:
                    if not isinstance(run, dict):
                        continue
                    if run.get("result") != "passed":
                        continue
                    if run.get("tests_failed") not in (0, None) or run.get("tests_skipped") not in (
                        0,
                        None,
                    ):
                        continue
                    executed = int(run.get("tests_executed", 0))
                    minimum = 1
                    if acceptance_id in {"Z-001"}:
                        minimum = 2
                    elif acceptance_id in {"Z-002", "Z-003"}:
                        minimum = 8
                    elif acceptance_id == "Z-004":
                        minimum = 12
                    elif acceptance_id == "Z-013":
                        minimum = 48
                    if executed < minimum:
                        messages.append(
                            f"INSUFFICIENT {acceptance_id} {run.get('environment', 'local')} tests_executed"  # noqa: E501
                        )
                        continue
                    artifact = run.get("artifact")
                    if not isinstance(artifact, dict):
                        continue
                    artifact_path = ROOT / str(artifact.get("path", ""))
                    if not artifact_path.exists():
                        messages.append(f"MISSING_ARTIFACT {acceptance_id}")
                        continue
                    actual = sha256(artifact_path.read_bytes()).hexdigest()
                    if actual != artifact.get("sha256"):
                        messages.append(
                            f"EVIDENCE_TAMPERED {acceptance_id} {run.get('run_id', '')}"
                        )
                        continue
                    tested = run.get("tested_commit_sha")
                    if not isinstance(tested, str) or not cat_file_exists(ROOT, tested):
                        messages.append("COMMIT_UNKNOWN")
                        continue
                    try:
                        changed = diff_name_only(ROOT, tested, "HEAD")
                    except RuntimeError:
                        changed = ["__unknown__"]
                    if any(
                        not any(
                            path == neutral_path
                            or (neutral_path.endswith("/") and path.startswith(neutral_path))
                            for neutral_path in neutral
                        )
                        for path in changed
                    ):
                        messages.append(f"STALE {acceptance_id} {run.get('run_id', '')}")
                        continue
                    passed = True
                    break
                status = "satisfied" if passed else ("insufficient" if messages else "insufficient")
        rows.append(
            {
                "id": acceptance_id,
                "status": status,
                "runs_checked": runs_checked,
                "messages": messages,
            }
        )
        if status != "satisfied":
            gate_exit = 1 if gate_exit == 0 else gate_exit

    report_path = ROOT / args.report if not Path(args.report).is_absolute() else Path(args.report)
    report = {
        "gate_commit_sha": head,
        "exit_code": gate_exit,
        "items": rows,
    }
    write_json(report_path, report)
    if gate_exit == 2:
        print("RELEASE_GATE ERROR")
    elif gate_exit == 1:
        count = sum(row["status"] != "satisfied" for row in rows)
        print(f"RELEASE_GATE FAIL {count}")
    else:
        print("RELEASE_GATE PASS")
    return gate_exit


if __name__ == "__main__":
    raise SystemExit(main())
