from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD^")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args()
    result = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", args.base, args.head],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print("SPEC_UPKEEP_ERROR git diff failed")
        return 2
    changed = {
        line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()
    }
    script_changed = sorted(
        path
        for path in changed
        if path.startswith("scripts/")
        and (path.rsplit("/", 1)[-1].startswith("check_") or path.endswith("release_gate.py"))
    )
    spec_changed = any(
        path.startswith(".kiro/specs/reuse-validation/") or path.startswith("docs/reference/")
        for path in changed
    )
    findings = [] if spec_changed else script_changed
    for path in findings:
        print(f"SPEC_UPKEEP_FAIL {path}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
