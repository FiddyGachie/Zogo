from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.evidence.junit import parse_junit


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--allow-skip-prefix", default="")
    args = parser.parse_args()
    bad_skips: list[str] = []
    total = 0
    failed = 0
    for raw in args.files:
        path = Path(raw)
        if not path.exists():
            print(f"JUNIT_MISSING {raw}")
            return 1
        try:
            counts = parse_junit(path)
        except ValueError as exc:
            print(f"JUNIT_MALFORMED {raw} {exc}")
            return 1
        total += counts.executed
        failed += counts.failed
        for name in counts.names:
            if name and ":" in name:
                message = name.rsplit(":", 1)[1]
                if not message.startswith(args.allow_skip_prefix):
                    bad_skips.append(name)
    if total == 0:
        print("JUNIT_ZERO_TESTS")
        return 1
    if bad_skips:
        for name in bad_skips:
            print(f"JUNIT_UNALLOWED_SKIP {name}")
        return 1
    if failed:
        print(f"JUNIT_FAILED {failed}")
        return 1
    print(f"JUNIT_OK tests={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
