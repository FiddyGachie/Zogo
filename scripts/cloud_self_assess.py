"""Assess the ZOGO repository itself: imports results produced by tools you run.

Usage: ``uv run python scripts/cloud_self_assess.py [--offline] [--skip-pip-audit]
[--skip-pnpm-audit] [--skip-ruff] [--write-snapshot [--force]] [--api-url URL]``
(or ``pnpm cloud:self-assess``).

The script runs the Python dependency audit, the JavaScript dependency audit and the Python
security lint rules of this repository, then imports the three result files through the running
local Cloud API (``local_checkout`` provider) and starts an assessment. It talks to the HTTP API
only and never imports the Cloud module. A tool that is missing, offline, failed, unsupported or
skipped is reported as SKIP with a fixed reason; nothing is invented and no placeholder is sent.

Exit codes: 0 no FAIL, 1 at least one FAIL, 2 precondition not met (wrong ZOGO_ENV, API down,
``local_checkout`` disabled, bad arguments).
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

try:
    from scripts import dev
    from scripts.cloud_self_assess_lib import core, flow, tools
except ImportError:  # run as a script: scripts/ is sys.path[0]
    import dev  # type: ignore[no-redef,import-not-found,unused-ignore]
    from cloud_self_assess_lib import (  # type: ignore[no-redef,import-not-found,unused-ignore]
        core,
        flow,
        tools,
    )

ROOT: Final = Path(__file__).resolve().parent.parent
OUT_DIR: Final = ROOT / "build" / "self-assessment"
EVIDENCE_DIR: Final = ROOT / "docs" / "evidence"
SCHEMA_PATH: Final = EVIDENCE_DIR / "schema" / "cloud-self-assessment.schema.json"
EXIT_OK: Final = dev.EXIT_OK
EXIT_FAIL: Final = dev.EXIT_FAIL
EXIT_PRECONDITION: Final = dev.EXIT_PRECONDITION
RAW_NAMES: Final = {
    "pip-audit": "pip-audit.json",
    "pnpm-audit": "pnpm-audit.json",
    "ruff": "ruff.json",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cloud_self_assess.py",
        description=(
            "Assess this repository: imports results produced by tools you run into the local "
            "Cloud API (local or test only)."
        ),
    )
    parser.add_argument("--api-url", default=dev.API_BASE, help="loopback API origin")
    parser.add_argument("--offline", action="store_true", help="skip the two audits")
    parser.add_argument("--skip-pip-audit", action="store_true")
    parser.add_argument("--skip-pnpm-audit", action="store_true")
    parser.add_argument("--skip-ruff", action="store_true")
    parser.add_argument("--write-snapshot", action="store_true", help="write the dated snapshot")
    parser.add_argument("--force", action="store_true", help="overwrite a snapshot of the same day")
    return parser


def skipped(name: str, import_format: str, reason: str) -> core.ScanOutcome:
    out = core.ScanOutcome(name, import_format)
    out.status, out.reason = "skipped", reason
    return out


def produce_scans(args: argparse.Namespace, run: tools.Runner) -> list[core.ScanOutcome]:
    """Run the three producers. A skipped scan is recorded, never faked."""
    scans: list[core.ScanOutcome] = []
    plan: list[tuple[str, str, bool, str, Callable[[tools.Runner], core.ScanOutcome]]] = [
        (
            "pip-audit",
            "pip_audit",
            bool(args.skip_pip_audit),
            "flag_skip_pip_audit",
            tools.produce_pip_audit,
        ),
        (
            "pnpm-audit",
            "npm_audit",
            bool(args.skip_pnpm_audit),
            "flag_skip_pnpm_audit",
            tools.produce_pnpm_audit,
        ),
        ("ruff", "sarif", bool(args.skip_ruff), "flag_skip_ruff", tools.produce_ruff),
    ]
    for name, import_format, skip_flag, skip_reason, producer in plan:
        if skip_flag:
            scans.append(skipped(name, import_format, skip_reason))
        elif args.offline and name != "ruff":
            scans.append(skipped(name, import_format, "flag_offline"))
        else:
            scans.append(producer(run))
    return scans


def git_state(run: tools.Runner) -> tuple[str | None, bool | None]:
    head = run(["git", "rev-parse", "HEAD"], 30.0)
    commit = head.stdout.strip() if head.returncode == 0 else ""
    status = run(["git", "status", "--porcelain"], 30.0)
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return (commit if len(commit) == 40 else None), dirty


def run(args: argparse.Namespace, runner: tools.Runner | None = None) -> int:
    from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
    from platform_core.seed import constants as seed

    warn_if_skip_ignored("cloud_self_assess")
    load_project_dotenv(ROOT)
    report = dev.Report(secrets=dev.collect_secrets(os.environ), live=True)
    refusal = core.gate(os.environ)
    if refusal:
        report.failed("gate", "environment", refusal)
        return EXIT_PRECONDITION
    report.passed("gate", "environment", f"ZOGO_ENV={os.environ['ZOGO_ENV']}")
    try:
        origin = core.parse_api_url(args.api_url)
    except ValueError as error:
        report.failed("gate", "api url", str(error))
        return EXIT_PRECONDITION
    tenant = next((t for t in seed.TENANTS if t.name == "tenant_alpha"), None)
    if tenant is None:
        report.failed("gate", "seed tenant", "tenant_alpha is not in the seed constants")
        return EXIT_PRECONDITION
    api = flow.Api(origin, str(tenant.id))
    try:
        health = dev.http("GET", origin + "/api/v1/health", timeout=5).status
    except OSError:
        health = 0
    if health != 200:
        report.failed(
            "preflight", "api reachable", f"health check gave HTTP {health}; run `pnpm dev`"
        )
        return EXIT_PRECONDITION
    report.passed("preflight", "api reachable", "HTTP 200")
    problem = flow.check_capabilities(api)
    if problem:
        report.failed("preflight", "local_checkout enabled", problem)
        return EXIT_PRECONDITION
    report.passed("preflight", "local_checkout enabled", "listed as enabled")

    execute: tools.Runner = runner or functools.partial(tools.subprocess_runner, cwd=ROOT)
    scans = produce_scans(args, execute)
    imported: list[core.ScanOutcome] = []
    for scan in scans:
        if scan.status == core.STATUS_IMPORTED:
            raw_path = OUT_DIR / RAW_NAMES[scan.name]
            flow.atomic_write(raw_path, json.dumps(scan.payload, indent=2) + "\n")
            scan.raw_file = RAW_NAMES[scan.name]
            imported.append(scan)
            report.passed("scan", scan.name, f"{scan.reason}, tool {scan.tool_version}")
        else:
            report.skipped("scan", scan.name, f"{scan.status}: {scan.reason}")

    executed_at = flow.utc_now_iso()
    full_name = f"local/{ROOT.name}"
    assessment = flow.Assessment()
    repository_id, why = flow.connect_repository(api, full_name)
    if repository_id is None:
        report.failed("repository", "connect local_checkout", why)
    else:
        report.passed("repository", "connect local_checkout", why)
        for scan in list(imported):
            ok, detail = flow.import_scan(api, repository_id, scan)
            if ok:
                report.passed("import", scan.name, detail)
            else:
                report.failed("import", scan.name, detail)
                scan.status, scan.reason = "tool_failed", "import_rejected"
                imported.remove(scan)
        assessment = flow.run_assessment(api, repository_id, full_name, imported, report)

    data = flow.build_report(
        executed_at,
        scans,
        assessment,
        report,
        {
            "offline": bool(args.offline),
            "skip_pip_audit": bool(args.skip_pip_audit),
            "skip_pnpm_audit": bool(args.skip_pnpm_audit),
            "skip_ruff": bool(args.skip_ruff),
            "write_snapshot": bool(args.write_snapshot),
        },
    )
    if args.write_snapshot:
        if report.exit_code:
            report.skipped("snapshot", "write snapshot", "a step failed; nothing written")
        else:
            commit, dirty = git_state(execute)
            snapshot = flow.build_snapshot(executed_at, commit, dirty, scans, assessment)
            target = EVIDENCE_DIR / f"cloud-self-assessment-{executed_at[:10]}.json"
            written, detail = flow.write_snapshot(
                snapshot,
                target,
                SCHEMA_PATH,
                root=str(ROOT),
                environ=os.environ,
                force=bool(args.force),
            )
            if written:
                report.passed("snapshot", "write snapshot", detail)
            else:
                report.failed("snapshot", "write snapshot", detail)
        data = {
            **data,
            "steps": [
                {"step": r.step, "name": r.name, "status": r.status.value, "reason": r.reason}
                for r in report.results
            ],
            "overall": "FAIL" if report.exit_code else "PASS",
        }
    flow.write_reports(OUT_DIR, data)
    counts = report.counts()
    print(
        f"\nPASS {counts['PASS']}  FAIL {counts['FAIL']}  SKIP {counts['SKIP']}  "
        f"-> {'FAIL' if report.exit_code else 'PASS'}"
    )
    print("Report: build/self-assessment/cloud-self-assessment-report.md and .json")
    code: int = report.exit_code
    return code


def main(argv: Sequence[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
