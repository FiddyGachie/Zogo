"""Talks to the Cloud HTTP API (loopback only) and writes the report and the snapshot."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

from . import SCRIPT_VERSION
from .core import (
    STATUS_IMPORTED,
    ScanOutcome,
    canonical_json,
    credential_values,
    cross_check,
    scrub_problems,
)

try:
    from scripts import dev
except ImportError:  # run as a script: scripts/ is sys.path[0]
    import dev  # type: ignore[no-redef,import-not-found,unused-ignore]

POLL_SECONDS: Final = 600.0
POLL_INTERVAL: Final = 2.0
TERMINAL_STATES: Final = frozenset({"succeeded", "failed", "cancelled", "needs_attention"})
FORMAT_NAMES: Final = frozenset({"sarif", "pip_audit", "npm_audit"})
SUBJECT: Final = "alice"  # seeded owner of tenant_alpha (Local_Test_Auth)
WORDING: Final = "imports results produced by tools you run"
SCHEMA_VERSION: Final = "1"
PAGE: Final = 200


@dataclass
class Api:
    """Requests to ``{origin}/api/v1`` as one subject in one tenant, app ``cloud``."""

    origin: str
    tenant_id: str
    subject: str = SUBJECT

    def call(
        self,
        method: str,
        path: str,
        *,
        body: object | None = None,
        extra: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ) -> Any:
        headers = {
            **dev.bearer(self.subject),
            "X-Zogo-App": "cloud",
            "X-Zogo-Tenant": self.tenant_id,
            **(extra or {}),
        }
        return dev.http(
            method, f"{self.origin}/api/v1{path}", headers=headers, body=body, timeout=timeout
        )


@dataclass
class Assessment:
    assessment_id: str | None = None
    state: str | None = None
    finding_ids: list[str] = field(default_factory=list)
    finding_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    cross_check_unknown: list[str] = field(default_factory=list)
    cross_check_done: bool = False
    identifiers_checked: int = 0
    gaps: list[str] = field(default_factory=list)


def _http_text(resp: Any) -> str:
    return f"HTTP {resp.status} {resp.error_code() or ''}".strip()


def idempotency_key(full_name: str, import_ids: Sequence[str]) -> str:
    """Same repository name and same imports give the same key on every run."""
    digest = hashlib.sha256(("|".join([full_name, *sorted(import_ids)])).encode()).hexdigest()
    return f"zogo-self-assess-{digest[:32]}"


# ----------------------------------------------------------------------- the API flow


def check_capabilities(api: Api) -> str | None:
    """Reason (a fixed code) when the API is not usable for this script, else None."""
    resp = api.call("GET", "/cloud/capabilities", timeout=10)
    body = resp.json()
    if resp.status != 200 or not isinstance(body, dict):
        return f"capabilities_unavailable ({_http_text(resp)})"
    for item in body.get("providers", []):
        if isinstance(item, dict) and item.get("provider_id") == "local_checkout":
            if item.get("enabled") is True:
                return None
            return f"local_checkout_disabled ({item.get('reason')})"
    return "local_checkout_not_listed"


def connect_repository(api: Api, full_name: str) -> tuple[str | None, str]:
    """``(repository_id, reason)``. Reuses an existing connection."""
    resp = api.call(
        "POST",
        "/cloud/repositories",
        body={"provider_id": "local_checkout", "full_name": full_name},
    )
    body = resp.json()
    if resp.status == 201 and isinstance(body, dict):
        return str(body["repository_id"]), "connected"
    if resp.error_code() == "repository_already_connected":
        listing = api.call("GET", "/cloud/repositories")
        rows = listing.json()
        if listing.status == 200 and isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and row.get("full_name") == full_name:
                    return str(row["repository_id"]), "reused_existing_connection"
        return None, f"already_connected_but_not_listed ({_http_text(listing)})"
    return None, _http_text(resp)


def import_scan(api: Api, repository_id: str, scan: ScanOutcome) -> tuple[bool, str]:
    """POST the document exactly as the current route accepts it.

    The current route reads ``?format_name=`` and the document as the JSON body. It has no
    ``generated_at`` parameter, so the tool run time is kept in the report only (design gap).
    """
    resp = api.call(
        "POST",
        f"/cloud/repositories/{repository_id}/scan-imports?format_name={quote(scan.import_format)}",
        body=scan.payload,
        timeout=60,
    )
    body = resp.json()
    if resp.status == 201 and isinstance(body, dict):
        scan.import_id = str(body.get("import_id"))
        count = body.get("result_count")
        scan.result_count = count if isinstance(count, int) else None
        return True, f"{scan.import_format}, {scan.result_count} results"
    return False, _http_text(resp)


def poll_assessment(
    api: Api,
    started: Mapping[str, Any],
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    limit: float = POLL_SECONDS,
) -> tuple[str | None, str]:
    """Terminal state, or None with a reason after ``limit`` seconds. No fetch when terminal."""
    state = started.get("state")
    deadline = clock() + limit
    while not (isinstance(state, str) and state in TERMINAL_STATES):
        if clock() >= deadline:
            return None, "timeout"
        sleep(POLL_INTERVAL)
        resp = api.call("GET", f"/cloud/assessments/{started.get('assessment_id')}")
        body = resp.json()
        if resp.status != 200 or not isinstance(body, dict):
            return None, f"state_unavailable ({_http_text(resp)})"
        state = body.get("state")
    return state, "terminal"


def fetch_findings(api: Api, wanted: set[str]) -> list[dict[str, Any]] | None:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        resp = api.call("GET", f"/cloud/findings?limit={PAGE}&offset={offset}")
        body = resp.json()
        if resp.status != 200 or not isinstance(body, list):
            return None
        rows += [r for r in body if isinstance(r, dict) and str(r.get("finding_id")) in wanted]
        if len(body) < PAGE:
            return rows
        offset += PAGE


def finding_identifiers(findings: Sequence[Mapping[str, Any]]) -> list[str]:
    """Advisory ids and SARIF rule ids that the report shows, taken from the findings."""
    found: list[str] = []
    for finding in findings:
        if finding.get("finding_type") == "code_weakness" and finding.get("rule_id"):
            found.append(str(finding["rule_id"]))
        elif finding.get("finding_type") == "vulnerable_dependency":
            for item in finding.get("evidence", []) or []:
                if isinstance(item, dict) and item.get("excerpt"):
                    found.append(str(item["excerpt"]))
    return found


def run_assessment(
    api: Api,
    repository_id: str,
    full_name: str,
    imported: Sequence[ScanOutcome],
    report: Any,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Assessment:
    result = Assessment()
    import_ids = [str(s.import_id) for s in imported]
    resp = api.call(
        "POST",
        f"/cloud/repositories/{repository_id}/assessments",
        body={"scan_import_ids": import_ids},
        extra={"Idempotency-Key": idempotency_key(full_name, import_ids)},
        timeout=120,
    )
    started = resp.json()
    if resp.status not in (200, 201) or not isinstance(started, dict):
        report.failed("assessment", "start assessment", _http_text(resp))
        return result
    result.assessment_id = str(started.get("assessment_id"))
    replay = resp.status == 200 and resp.headers.get("idempotent-replay") == "true"
    report.passed("assessment", "start assessment", "replayed" if replay else "started")
    state, why = poll_assessment(api, started, clock=clock, sleep=sleep)
    result.state = state
    if state is None:
        report.failed("assessment", "reach terminal state", why)
        return result
    if state != "succeeded":
        report.failed("assessment", "reach terminal state", f"state {state}")
        return result
    report.passed("assessment", "reach terminal state", f"state {state}")
    raw_ids = started.get("finding_ids")
    result.finding_ids = [str(i) for i in raw_ids] if isinstance(raw_ids, list) else []
    rr = api.call("GET", f"/cloud/assessments/{result.assessment_id}/risk-report")
    risk = rr.json()
    if rr.status != 200 or not isinstance(risk, dict):
        report.failed("assessment", "fetch risk report", _http_text(rr))
        return result
    report.passed("assessment", "fetch risk report", "HTTP 200")
    limits = risk.get("limitations")
    result.limitations = sorted(str(x) for x in limits) if isinstance(limits, list) else []
    if not imported:
        result.gaps.append("no_scan_imported_not_reported_by_api")
        result.limitations = sorted({*result.limitations, "no_scan_imported"})
    bands = {
        str(i.get("finding_id")): str(i.get("risk_band"))
        for i in risk.get("items", [])
        if isinstance(i, dict)
    }
    findings = fetch_findings(api, set(result.finding_ids))
    if findings is None:
        report.failed("assessment", "list findings", "findings_unavailable")
        return result
    result.finding_counts = {
        "by_finding_type": dict(Counter(str(f.get("finding_type")) for f in findings)),
        "by_risk_band": dict(
            Counter(bands.get(str(f.get("finding_id")), "unscored") for f in findings)
        ),
    }
    idents = finding_identifiers(findings)
    result.identifiers_checked = len(idents)
    result.cross_check_unknown = cross_check(idents, [s.payload for s in imported])
    result.cross_check_done = True
    if result.cross_check_unknown:
        report.failed(
            "assessment",
            "identifiers occur in imported files",
            "not in any imported file: " + ", ".join(result.cross_check_unknown[:20]),
        )
    else:
        report.passed("assessment", "identifiers occur in imported files", f"{len(idents)} checked")
    # The current API exposes none of these; reported as gaps, never guessed.
    result.gaps += [
        "unmatched_dependency_count_not_exposed",
        "snapshot_commit_and_working_tree_dirty_not_exposed",
    ]
    return result


# ----------------------------------------------------------------------- outputs


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def build_report(
    executed_at: str,
    scans: Sequence[ScanOutcome],
    assessment: Assessment,
    report: Any,
    flags: Mapping[str, object],
) -> dict[str, Any]:
    return {
        "script_version": SCRIPT_VERSION,
        "wording": WORDING,
        "executed_at": executed_at,
        "flags": dict(flags),
        "tools": {s.name: s.tool_version for s in scans},
        "scans": [s.to_dict() for s in scans],
        "assessment": {
            "assessment_id": assessment.assessment_id,
            "state": assessment.state,
            "finding_counts": assessment.finding_counts,
            "limitations": assessment.limitations,
            "unmatched_dependency_records": None,
            "snapshot_commit": None,
            "working_tree_dirty": None,
        },
        "cross_check": {
            "performed": assessment.cross_check_done,
            "identifiers_checked": assessment.identifiers_checked,
            "unknown_identifiers": assessment.cross_check_unknown,
        },
        "gaps": assessment.gaps,
        "steps": [
            {"step": r.step, "name": r.name, "status": r.status.value, "reason": r.reason}
            for r in report.results
        ],
        "overall": "FAIL" if report.exit_code else "PASS",
    }


def render_markdown(data: Mapping[str, Any]) -> str:
    lines = [
        "# ZOGO Cloud self-assessment report",
        "",
        f"This script {WORDING}. Overall: **{data['overall']}**. Executed {data['executed_at']}.",
        "",
        "A SKIP is not a pass. The reason says which tool result is missing.",
        "",
        "| Scan | Status | Reason | Tool version | Results |",
        "| --- | --- | --- | --- | --- |",
    ]
    for scan in data["scans"]:
        lines.append(
            f"| {scan['scan']} | {scan['status']} | {scan['reason']} | "
            f"{scan.get('tool_version') or '-'} | {scan.get('result_count', '-')} |"
        )
    for scan in data["scans"]:
        for note in scan.get("notes", []):
            lines.append(f"\n{scan['scan']}: {note}")
        if scan.get("dropped_fields"):
            lines.append(f"\n{scan['scan']} dropped fields: {', '.join(scan['dropped_fields'])}")
        for gap in scan.get("gaps", []):
            lines.append(f"\n{scan['scan']} gap: {gap}")
    assessment = data["assessment"]
    lines += [
        "",
        f"Assessment: {assessment['assessment_id']} ({assessment['state']}).",
        f"Finding counts: {json.dumps(assessment['finding_counts'], sort_keys=True)}",
        f"Limitations: {', '.join(assessment['limitations']) or 'none reported'}",
        f"Cross-check: {data['cross_check']['identifiers_checked']} identifiers checked, "
        f"{len(data['cross_check']['unknown_identifiers'])} not in an imported file.",
        "",
        "Gaps against the design: " + (", ".join(data["gaps"]) or "none"),
        "",
        "| Status | Step | Check | Reason |",
        "| --- | --- | --- | --- |",
    ]
    for step in data["steps"]:
        reason = str(step["reason"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {step['status']} | {step['step']} | {step['name']} | {reason} |")
    return "\n".join(lines) + "\n"


def write_reports(out_dir: Path, data: Mapping[str, Any]) -> tuple[Path, Path]:
    json_path = out_dir / "cloud-self-assessment-report.json"
    md_path = out_dir / "cloud-self-assessment-report.md"
    atomic_write(json_path, canonical_json(data) + "\n")
    atomic_write(md_path, render_markdown(data))
    return json_path, md_path


def build_snapshot(
    executed_at: str,
    zogo_commit: str | None,
    dirty: bool | None,
    scans: Sequence[ScanOutcome],
    assessment: Assessment,
) -> dict[str, Any]:
    """Allowlist copy: only these named fields reach the snapshot."""
    return {
        "schema_version": SCHEMA_VERSION,
        "executed_at": executed_at,
        "zogo_commit": zogo_commit,
        "working_tree_dirty": dirty,
        "provider_id": "local_checkout",
        "tools": {s.name: s.tool_version for s in scans},
        "scans": [
            {
                "scan": s.name,
                "status": s.status,
                "result_count": s.result_count if s.status == STATUS_IMPORTED else None,
            }
            for s in scans
        ],
        "finding_counts": assessment.finding_counts,
        "limitations": assessment.limitations,
        "cross_check": {
            "performed": assessment.cross_check_done,
            "unknown_identifier_count": len(assessment.cross_check_unknown),
        },
    }


def write_snapshot(
    snapshot: Mapping[str, Any],
    target: Path,
    schema_path: Path,
    *,
    root: str,
    environ: Mapping[str, str],
    force: bool,
) -> tuple[bool, str]:
    """``(written, reason)``. Nothing is written when any check fails."""
    if target.exists() and not force:
        return False, "target_exists_use_force"
    text = canonical_json(snapshot)
    problems = scrub_problems(text, root=root, secret_values=credential_values(environ))
    if problems:
        return False, "scrub_failed: " + ", ".join(problems)
    if not schema_path.is_file():
        return False, "schema_file_missing"
    try:
        import jsonschema  # type: ignore[import-untyped]

        jsonschema.validate(snapshot, json.loads(schema_path.read_text(encoding="utf-8")))
    except ImportError:
        return False, "schema_validator_unavailable"
    except Exception as error:  # noqa: BLE001  (jsonschema error classes vary)
        return False, f"schema_validation_failed ({type(error).__name__})"
    atomic_write(target, json.dumps(snapshot, indent=2, sort_keys=True) + "\n")
    return True, "written"


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
