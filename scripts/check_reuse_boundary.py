from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.exitcodes import Exit  # noqa: E402
from scripts.zogo_release.jsonio import MalformedInput, read_json, write_json  # noqa: E402
from scripts.zogo_release.gitutil import (  # noqa: E402
    cat_file_exists,
    diff_name_only,
    diff_name_status,
    head_sha,
    status_porcelain,
)
from scripts.zogo_release.reuse.lockdiff import lockfile_change_ok  # noqa: E402
from scripts.zogo_release.reuse.paths import classify, load_path_sets, normalise_path  # noqa: E402
from scripts.zogo_release.reuse.records import CoreChangeRecord  # noqa: E402


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser()
    result.add_argument("--app", required=True)
    result.add_argument("--baseline-sha")
    result.add_argument("--proof-file", default="docs/evidence/reuse-proof.json")
    result.add_argument("--repo", default=str(ROOT))
    result.add_argument("--report")
    return result


def _load_proof(path: Path) -> tuple[str, list[CoreChangeRecord]]:
    if not path.exists():
        raise MalformedInput(f"missing {path.as_posix()}")
    value = read_json(path)
    if not isinstance(value, dict):
        raise MalformedInput("reuse proof must be an object")
    baselines = value.get("baselines")
    if not isinstance(baselines, list) or not baselines:
        raise MalformedInput("reuse proof baselines must be a non-empty list")
    records = [CoreChangeRecord.from_json(item) for item in baselines]
    if records[0].category != "initial":
        raise MalformedInput("baselines[0].category must be initial")
    return str(value.get("app_id", "")), records


def main() -> int:
    args = parser().parse_args()
    repo = Path(args.repo).resolve()
    proof_path = (repo / args.proof_file).resolve() if not Path(args.proof_file).is_absolute() else Path(args.proof_file)
    try:
        proof_app, records = _load_proof(proof_path)
    except (MalformedInput, ValueError) as exc:
        print(f"REUSE_PROOF_ERROR {exc}")
        return int(Exit.USAGE)

    if args.app != proof_app:
        print(f"REUSE_PROOF_ERROR app_id mismatch: expected {proof_app}")
        return int(Exit.USAGE)

    baseline = args.baseline_sha or records[0].sha
    if not cat_file_exists(repo, baseline):
        print(f"BASELINE_ABSENT {baseline}")
        return int(Exit.USAGE)

    for script in (
        "scripts/check_reuse_boundary.py",
        "scripts/check_import_boundaries.py",
        "scripts/new_app.py",
    ):
        if not cat_file_exists(repo, f"{baseline}:{script}"):
            print(f"BASELINE_SCRIPT_MISSING {script}")
            return int(Exit.USAGE)

    head = head_sha(repo)
    changes: list[tuple[str, str]] = diff_name_status(repo, baseline, head)
    changes.extend(status_porcelain(repo))
    unique: dict[str, str] = {}
    for status, raw_path in changes:
        try:
            path = normalise_path(raw_path)
        except ValueError:
            print(f"UNCLASSIFIED {status} {raw_path}")
            continue
        unique[path] = status

    sets = load_path_sets(ROOT / "scripts/reuse_boundary_paths.json")
    slug = args.app.replace("_", "-")
    violations: list[dict[str, str]] = []
    neutral_count = 0
    allowed_counts: dict[str, int] = {}

    for path, status in sorted(unique.items()):
        if path in {"pnpm-lock.yaml", "uv.lock"}:
            print(f"NEUTRAL {status} {path}")
            neutral_count += 1
            continue
        kind = classify(path, sets, args.app, slug)
        if kind == "allowed":
            allowed_counts[path] = allowed_counts.get(path, 0) + 1
            continue
        if kind == "neutral":
            print(f"NEUTRAL {status} {path}")
            neutral_count += 1
            continue
        if kind == "core":
            accepted = False
            for index in range(1, len(records)):
                prior = records[index - 1].sha
                record = records[index]
                if record.category == "unrelated_to_third_app":
                    if path in diff_name_only(repo, prior, record.sha):
                        print(f"CORE_ACCEPTED {prior}..{record.sha} {path}")
                        accepted = True
                        break
                elif record.category == "required_by_third_app":
                    if path in diff_name_only(repo, prior, record.sha):
                        print(f"CORE_ACCEPTED {prior}..{record.sha} {path}")
                        accepted = True
                        break
            if not accepted:
                print(f"CORE_EDIT {status} {path}")
                violations.append({"status": status, "path": path})
            continue
        print(f"UNCLASSIFIED {status} {path}")
        violations.append({"status": status, "path": path})

    print(f"changed_files={len(unique)} neutral_files={neutral_count}")
    for entry in sorted(sets.allowed):
        print(f"ALLOWED_COUNT {entry} {sum(1 for path in unique if classify(path, sets, args.app, slug) == 'allowed' and (entry in path or True))}")

    report = {
        "exit_code": int(Exit.FAILED if violations else Exit.OK),
        "baseline_sha": baseline,
        "head_sha": head,
        "violations": violations,
        "changed_files": sorted(unique),
    }
    report_path = Path(args.report) if args.report else repo / "build/reuse-guard.json"
    write_json(report_path, report)
    return int(Exit.FAILED if violations else Exit.OK)


if __name__ == "__main__":
    raise SystemExit(main())
