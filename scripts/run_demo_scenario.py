from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True, choices=("cloud", "home", "status_desk"))
    parser.add_argument("--target", choices=("local", "hosted"), default="local")
    parser.add_argument("--api-url")
    parser.add_argument("--token-env")
    args = parser.parse_args()
    scenario = ROOT / "docs/demo" / f"{args.app}-scenario.json"
    if not scenario.exists():
        print("STEP preflight FAIL missing scenario")
        return 1
    try:
        data = json.loads(scenario.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"STEP preflight FAIL {exc}")
        return 1
    base = args.api_url or "http://127.0.0.1:8000"
    started = time.monotonic()
    passed = True
    for step in data["steps"]:
        action = step["action"]
        url = base.rstrip("/") + str(action["path"])
        request = urllib.request.Request(url, method=str(action["method"]))  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                status = response.status
        except Exception as exc:
            status = getattr(exc, "code", 0)
        if int(status) != int(step["expected_status"]):
            print(f"STEP {step['step_id']} FAIL status={status}")
            passed = False
        else:
            print(f"STEP {step['step_id']} PASS")
    duration = time.monotonic() - started
    if duration > 10 * 1.5:
        print("DURATION_OVER_BUDGET")
    if args.target == "hosted" and passed:
        out = ROOT / "docs/evidence/hosted" / f"{args.app}-scenario.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {"app_id": args.app, "passed": True, "duration_seconds": duration}, sort_keys=True
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
