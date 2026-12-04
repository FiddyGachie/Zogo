from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report")
    args = parser.parse_args()
    findings: list[str] = []
    apps = ("cloud", "home", "status_desk")
    templates: list[tuple[str, Path]] = [
        ("cloud", ROOT / "docs/deployment/env/cloud.api.env.template"),
        ("home", ROOT / "docs/deployment/env/home.api.env.template"),
        ("status_desk", ROOT / "docs/deployment/env/status_desk.api.env.template"),
        ("cloud", ROOT / "apps/zogo-cloud/web/.env.example"),
        ("home", ROOT / "apps/zogo-home/web/.env.example"),
        ("status_desk", ROOT / "apps/status-desk/web/.env.example"),
    ]
    if not (ROOT / "apps/zogo-cloud/web/.env.example").exists():
        return 0

    for app, path in templates:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name = line.split("=", 1)[0].strip()
            if path.as_posix().endswith("/.env.example"):
                if not name.startswith("VITE_"):
                    findings.append(f"ENV_FRONTEND_NAME {path.relative_to(ROOT).as_posix()} {name}")
            for suffix in apps:
                if suffix != app and (suffix.upper() in name or f"_{suffix.upper()}" in name):
                    findings.append(f"ENV_CROSS_APP {path.relative_to(ROOT).as_posix()} {name}")
    for finding in sorted(set(findings)):
        print(finding)
    if args.report:
        import json

        report = ROOT / args.report if not Path(args.report).is_absolute() else Path(args.report)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(
            json.dumps({"exit_code": 1 if findings else 0, "findings": findings}, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
