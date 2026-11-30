from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _component_rows(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("| component |")), None)
    if start is None:
        return []
    header = [cell.strip() for cell in lines[start].strip("|").split("|")]
    rows: list[dict[str, str]] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        values = [cell.strip() for cell in line.strip("|").split("|")]
        if len(values) != len(header):
            continue
        rows.append(dict(zip(header, values, strict=True)))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-age-days", type=int, default=30)
    args = parser.parse_args()
    path = ROOT / "docs/hosting-matrix.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        print("HOSTING_FIELD_MISSING docs/hosting-matrix.md")
        return 2
    rows = _component_rows(text)
    if not rows:
        print("HOSTING_FIELD_MISSING docs/hosting-matrix.md:component table")
        return 2
    today = date.today()
    findings: list[str] = []
    for row in rows:
        provider = row.get("provider", "")
        if provider in {"", "(unselected)", "(unverified)"}:
            continue
        verified_on = row.get("verified_on", "")
        source_url = row.get("source_url", "")
        if not verified_on:
            findings.append(f"HOSTING_FIELD_MISSING {row.get('component','')} verified_on")
            continue
        if not re.match(r"^https://", source_url):
            findings.append(f"HOSTING_FIELD_MISSING {row.get('component','')} source_url")
        try:
            verified = date.fromisoformat(verified_on)
        except ValueError:
            findings.append(f"HOSTING_FIELD_MISSING {row.get('component','')} verified_on")
            continue
        age = (today - verified).days
        if verified > today:
            findings.append(f"HOSTING_FUTURE {row.get('component','')} {verified_on}")
        elif age > args.max_age_days:
            findings.append(f"HOSTING_STALE {row.get('component','')} {verified_on}")
        runtime = row.get("runtime_version", "")
        if runtime:
            match = re.match(r"(\d+)\.(\d+)", runtime)
            if match and (int(match.group(1)), int(match.group(2))) < (3, 10):
                findings.append(f"HOSTING_RUNTIME_LOW {row.get('component','')} {runtime}")
        if row.get("cost_risk") == "uncapped":
            if not row.get("acknowledged_by"):
                findings.append(f"HOSTING_UNCAPPED {row.get('component','')}")
    if not findings and all(row.get("provider") in {"", "(unselected)"} for row in rows):
        findings.append("HOSTING_FACT_MISSING no selected hosting provider")
    for finding in sorted(set(findings)):
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
