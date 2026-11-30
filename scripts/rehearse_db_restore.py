from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    del args.target
    print("DB_RESTORE_REHEARSAL_NOT_RUN")
    report = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "source_row_counts": {},
        "target_row_counts": {},
        "result": "not_run",
        "duration_seconds": 0,
    }
    path = ROOT / "docs/evidence/hosting/restore-rehearsal.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
