#!/usr/bin/env python3
"""Filter high and critical dependency findings through the vulnerability allowlist.

platform-foundation Requirements 15.3 and 15.4.

Inputs are the JSON reports written by the scanners; this script never runs a scanner and
never touches the network:

- ``pip-audit --format json`` (Python, run against an export of ``uv.lock``)
- ``pnpm audit --json`` (JavaScript, run against ``pnpm-lock.yaml``)

Severity rules:

- pip-audit reports carry no severity. A pip-audit finding without a ``severity`` field is
  treated as ``unknown`` and blocks like ``high``, so the check fails closed. A finding is
  only released by an active allowlist entry.
- pnpm audit reports carry a severity. Only ``high`` and ``critical`` block; ``low``,
  ``moderate`` and ``info`` do not.

Allowlist entries live in a Markdown table in ``docs/security/vulnerability-allowlist.md``
with the columns: Advisory ID, Package, Justification, Owner, Entry date, Expiry. An entry is
treated as absent when any field is empty, a date is not ISO ``YYYY-MM-DD``, the expiry is
before today, the expiry is before the entry date, or the expiry is more than 90 days after
the entry date.

Exit status: 0 when no blocking finding remains, 1 when one does, 2 on unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ALLOWLIST = ROOT / "docs" / "security" / "vulnerability-allowlist.md"
MAX_ENTRY_DAYS = 90
BLOCKING_SEVERITIES = frozenset({"high", "critical", "unknown"})
KNOWN_SEVERITIES = frozenset({"info", "low", "moderate", "medium", "high", "critical"})

ALLOWLIST_HEADER = (
    "advisory id",
    "package",
    "justification",
    "owner",
    "entry date",
    "expiry",
)


class InputError(Exception):
    """A scanner report could not be read or has an unexpected shape."""


@dataclass(frozen=True)
class AllowlistEntry:
    advisory_id: str
    package: str
    justification: str
    owner: str
    entry_date: date | None
    expiry: date | None
    line: int


@dataclass(frozen=True)
class Finding:
    ecosystem: str
    advisory_ids: frozenset[str]
    package: str
    severity: str


def normalize_package(name: str) -> str:
    """PEP 503 style normalization; harmless for npm names."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def normalize_advisory(advisory_id: str) -> str:
    return advisory_id.strip().upper()


def parse_allowlist(text: str) -> list[AllowlistEntry]:
    """Read every data row of every table whose header matches the allowlist columns."""
    entries: list[AllowlistEntry] = []
    in_table = False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line.startswith("|"):
            in_table = False
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if tuple(cell.lower() for cell in cells) == ALLOWLIST_HEADER:
            in_table = True
            continue
        if not in_table or all(set(cell) <= set("-: ") for cell in cells):
            continue
        if len(cells) != len(ALLOWLIST_HEADER):
            continue
        advisory, package, justification, owner, entered, expiry = cells
        entries.append(
            AllowlistEntry(
                advisory_id=advisory,
                package=package,
                justification=justification,
                owner=owner,
                entry_date=_parse_date(entered),
                expiry=_parse_date(expiry),
                line=number,
            )
        )
    return entries


def _parse_date(value: str) -> date | None:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def entry_problem(entry: AllowlistEntry, today: date) -> str | None:
    """Return why the entry counts as absent, or None when it is active."""
    if not all((entry.advisory_id, entry.package, entry.justification, entry.owner)):
        return "missing advisory ID, package, justification or owner"
    if entry.entry_date is None or entry.expiry is None:
        return "entry date or expiry is not an ISO date"
    if entry.expiry < entry.entry_date:
        return "expiry is before the entry date"
    if entry.expiry - entry.entry_date > timedelta(days=MAX_ENTRY_DAYS):
        return f"expiry is more than {MAX_ENTRY_DAYS} days after the entry date"
    if entry.expiry < today:
        return "expired"
    return None


def active_entries(entries: Iterable[AllowlistEntry], today: date) -> list[AllowlistEntry]:
    return [entry for entry in entries if entry_problem(entry, today) is None]


def _as_mapping(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise InputError(f"{what} must be a JSON object")
    return value


def parse_pip_audit(report: object) -> list[Finding]:
    root = _as_mapping(report, "pip-audit report")
    dependencies = root.get("dependencies")
    if not isinstance(dependencies, list):
        raise InputError("pip-audit report has no 'dependencies' list")
    findings: list[Finding] = []
    for dependency in dependencies:
        dep = _as_mapping(dependency, "pip-audit dependency")
        name = dep.get("name")
        vulns = dep.get("vulns", [])
        if not isinstance(name, str) or not isinstance(vulns, list):
            raise InputError("pip-audit dependency has an unexpected shape")
        for vuln in vulns:
            item = _as_mapping(vuln, "pip-audit vulnerability")
            ids = {str(item["id"])} if "id" in item else set()
            aliases = item.get("aliases", [])
            if isinstance(aliases, list):
                ids.update(str(alias) for alias in aliases)
            severity = item.get("severity")
            findings.append(
                Finding(
                    ecosystem="python",
                    advisory_ids=frozenset(normalize_advisory(i) for i in ids),
                    package=name,
                    severity=_normalize_severity(severity),
                )
            )
    return findings


def parse_pnpm_audit(report: object) -> list[Finding]:
    root = _as_mapping(report, "pnpm audit report")
    if "error" in root:
        raise InputError("pnpm audit report contains an error object")
    advisories = root.get("advisories", {})
    if not isinstance(advisories, dict):
        raise InputError("pnpm audit report 'advisories' must be an object")
    findings: list[Finding] = []
    for key, advisory in advisories.items():
        item = _as_mapping(advisory, "pnpm audit advisory")
        ids = {str(key)}
        for field in ("github_advisory_id", "id"):
            if item.get(field):
                ids.add(str(item[field]))
        cves = item.get("cves", [])
        if isinstance(cves, list):
            ids.update(str(cve) for cve in cves)
        package = item.get("module_name")
        if not isinstance(package, str):
            raise InputError("pnpm audit advisory has no 'module_name'")
        findings.append(
            Finding(
                ecosystem="javascript",
                advisory_ids=frozenset(normalize_advisory(i) for i in ids),
                package=package,
                severity=_normalize_severity(item.get("severity")),
            )
        )
    return findings


def _normalize_severity(value: object) -> str:
    if isinstance(value, str) and value.strip().lower() in KNOWN_SEVERITIES:
        return value.strip().lower()
    return "unknown"


def is_blocking_severity(severity: str) -> bool:
    return severity in BLOCKING_SEVERITIES


def is_allowlisted(finding: Finding, entries: Iterable[AllowlistEntry]) -> bool:
    package = normalize_package(finding.package)
    return any(
        normalize_advisory(entry.advisory_id) in finding.advisory_ids
        and normalize_package(entry.package) == package
        for entry in entries
    )


def blocking_findings(
    findings: Iterable[Finding], entries: Iterable[AllowlistEntry], today: date
) -> list[Finding]:
    """High, critical and unknown-severity findings with no active allowlist entry."""
    active = active_entries(entries, today)
    return [
        f for f in findings if is_blocking_severity(f.severity) and not is_allowlisted(f, active)
    ]


def _load_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read {path}: {exc}") from exc


def _describe(finding: Finding) -> str:
    ids = ", ".join(sorted(finding.advisory_ids)) or "no advisory ID"
    return f"{finding.ecosystem}: {finding.package} [{ids}] severity={finding.severity}"


def run(
    allowlist: Path,
    pip_audit: Path | None,
    pnpm_audit: Path | None,
    today: date,
) -> int:
    try:
        text = allowlist.read_text(encoding="utf-8") if allowlist.exists() else ""
    except OSError as exc:
        print(f"error: cannot read {allowlist}: {exc}", file=sys.stderr)
        return 2
    entries = parse_allowlist(text)
    for entry in entries:
        problem = entry_problem(entry, today)
        if problem is not None:
            print(
                f"warning: allowlist line {entry.line} ({entry.advisory_id}) ignored: {problem}",
                file=sys.stderr,
            )
    findings: list[Finding] = []
    try:
        if pip_audit is not None:
            findings.extend(parse_pip_audit(_load_json(pip_audit)))
        if pnpm_audit is not None:
            findings.extend(parse_pnpm_audit(_load_json(pnpm_audit)))
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    blocked = blocking_findings(findings, entries, today)
    for finding in blocked:
        print(f"blocking: {_describe(finding)}", file=sys.stderr)
    print(f"{len(findings)} finding(s) scanned, {len(blocked)} blocking")
    return 1 if blocked else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--allowlist", type=Path, default=DEFAULT_ALLOWLIST)
    parser.add_argument("--pip-audit", type=Path, help="pip-audit --format json output")
    parser.add_argument("--pnpm-audit", type=Path, help="pnpm audit --json output")
    parser.add_argument("--today", type=date.fromisoformat, default=None, help="YYYY-MM-DD")
    args = parser.parse_args(argv)
    if args.pip_audit is None and args.pnpm_audit is None:
        parser.error("provide --pip-audit and/or --pnpm-audit")
    return run(args.allowlist, args.pip_audit, args.pnpm_audit, args.today or date.today())


if __name__ == "__main__":
    sys.exit(main())
