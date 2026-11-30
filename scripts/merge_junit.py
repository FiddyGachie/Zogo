from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.evidence.merge import merge_junit
from scripts.zogo_release.jsonio import write_json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--out", default="build/junit/all.xml")
    args = parser.parse_args()
    try:
        merged = merge_junit([Path(path) for path in args.inputs])
    except (ValueError, OSError) as exc:
        print(f"JUNIT_MERGE_ERROR {exc}")
        return 1
    out = ROOT / args.out if not Path(args.out).is_absolute() else Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f'<testsuites tests="{merged.tests}" failures="{merged.failures}" skipped="{merged.skipped}"></testsuites>\n',
        encoding="utf-8",
    )
    print(f"JUNIT_MERGED tests={merged.tests} failures={merged.failures} skipped={merged.skipped}")
    return 1 if merged.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
