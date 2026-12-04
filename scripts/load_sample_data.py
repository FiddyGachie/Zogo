"""Load the generic sample datasets in ``config/sample-data/`` through the running HTTP API.

Usage: ``uv run python scripts/load_sample_data.py [--only cloud,home,status-desk] [--reset]``
(or ``pnpm dev:sample-data``).

Everything goes through ``http://127.0.0.1:8001/api/v1`` with ``Bearer test:<subject>`` tokens, so
validation, authentication, authorization, policy and tenant isolation all run exactly as they
do for a user. Nothing writes to the database directly.

* Refuses unless ``ZOGO_ENV`` is ``local`` or ``test`` (the same gate as ``dev.py``).
* Idempotent. Repositories and households are found by their stable sample names, scan imports by
  the SHA-256 of their canonical payload, assessments by an Idempotency-Key derived from the names.
  Existing records are reported as SKIP.
* A feature the API does not offer is a SKIP with the precise reason. Nothing is faked.
* ``--reset`` removes only what the API lets it remove for sample records (running simulations it
  started). Cloud and Home have no delete endpoints; see ``config/sample-data/README.md``.
* Writes ``build/dev/sample-data-report.{json,md}``. Output names records and steps, never secrets.

Exit codes: 0 no FAIL, 1 at least one FAIL, 2 precondition not met (nothing was loaded).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote, urlsplit

try:
    from scripts import dev
except ImportError:  # run as a script: scripts/ is sys.path[0]
    import dev  # type: ignore[no-redef,import-not-found,unused-ignore]

ROOT: Final = Path(__file__).resolve().parent.parent
SAMPLE_DIR: Final = ROOT / "config" / "sample-data"
SCENARIO_DIR: Final = ROOT / "apps" / "zogo-home" / "domain" / "scenarios"
OUT_DIR: Final = dev.BUILD_DIR
REPORT_JSON: Final = "sample-data-report.json"
REPORT_MD: Final = "sample-data-report.md"
STATE_FILE: Final = "sample-data-state.json"

EXIT_OK: Final = dev.EXIT_OK
EXIT_FAIL: Final = dev.EXIT_FAIL
EXIT_PRECONDITION: Final = dev.EXIT_PRECONDITION

APPS: Final = ("cloud", "home", "status-desk")
KEY_PREFIX: Final = "zogo-sample-"
SCAN_FORMATS: Final = frozenset({"sarif", "pip_audit", "npm_audit"})
FAILURE_MODES: Final = frozenset({"none", "valve_stuck_open", "device_timeout", "provider_error"})
WRITER_ROLES: Final = frozenset({"admin", "owner"})
MEMBER_ROLES: Final = frozenset({"member", "admin", "owner"})
# HTTP codes and error codes that mean "this API feature is not wired", not "the data is bad".
GAP_STATUSES: Final = frozenset({501, 503})
GAP_CODES: Final = frozenset(
    {
        "provider_unsupported",
        "storage_unavailable",
        "containment_disabled",
        "remediation_disabled",
        "not_implemented",
        "app_not_installed",
    }
)
FORBIDDEN_IDENTIFIERS: Final = (
    re.compile(r"\bCVE-\d{4}-\d{4,}\b", re.IGNORECASE),
    re.compile(r"\bGHSA(?:-[a-z0-9]{4}){3}\b", re.IGNORECASE),
    re.compile(r"\bPYSEC-\d{4}-\d+\b", re.IGNORECASE),
    re.compile(r"\bRUSTSEC-\d{4}-\d+\b", re.IGNORECASE),
    re.compile(r"\bGO-\d{4}-\d+\b"),
)
ADVISORY_ID: Final = re.compile(r"^ZOGO-SAMPLE-\d{4}$")
RULE_ID: Final = re.compile(r"^SAMPLE-RULE-\d{3}$")
SAMPLE_REPO: Final = re.compile(r"^sample-org(?:-[a-z]+)?/[a-z0-9][a-z0-9-]*$")
EMAIL: Final = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE: Final = re.compile(r"\+?\d[\d\s().-]{5,}\d")
MIN_PHONE_DIGITS: Final = 7
MAX_ADVANCE_SECONDS: Final = 600


# --------------------------------------------------------------------------- pure helpers


def gate(environ: Mapping[str, str]) -> str | None:
    """Error message unless ``ZOGO_ENV`` is local or test. Reuses the ``dev.py`` gate."""
    message: str | None = dev.gate_environment(environ)
    return message


def idempotency_key(app: str, kind: str, name: str) -> str:
    """Stable Idempotency-Key for a sample record: same inputs, same key, on every run."""
    digest = hashlib.sha256(f"{app}|{kind}|{name}".encode()).hexdigest()
    return f"{KEY_PREFIX}{digest[:32]}"


def canonical_checksum(payload: object) -> str:
    """SHA-256 of the canonical JSON the Cloud store hashes (sorted keys, compact separators)."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def find_forbidden_identifiers(text: str) -> list[str]:
    """Pattern names (never matched text) of real-world advisory identifiers found in ``text``."""
    return [p.pattern for p in FORBIDDEN_IDENTIFIERS if p.search(text)]


def personal_data_problem(value: str) -> str | None:
    """Reason when ``value`` looks like an email or a phone number of 7+ digits (boundary H9)."""
    if EMAIL.search(value):
        return "looks like an email address"
    for match in PHONE.finditer(value):
        if sum(ch.isdigit() for ch in match.group(0)) >= MIN_PHONE_DIGITS:
            return "looks like a telephone number"
    return None


def scan_identifier_problems(format_name: str, payload: object) -> list[str]:
    """Advisory and rule ids in a scan must be the obviously fictional ZOGO-SAMPLE / SAMPLE-RULE."""
    problems: list[str] = []
    if not isinstance(payload, dict):
        return problems
    if format_name == "pip_audit":
        for dep in payload.get("dependencies", []) or []:
            for vuln in (dep.get("vulns", []) if isinstance(dep, dict) else []) or []:
                vid = vuln.get("id") if isinstance(vuln, dict) else None
                if not isinstance(vid, str) or not ADVISORY_ID.match(vid):
                    problems.append("pip_audit advisory id is not ZOGO-SAMPLE-NNNN")
    elif format_name == "sarif":
        for run in payload.get("runs", []) or []:
            if not isinstance(run, dict):
                continue
            for result in run.get("results", []) or []:
                rid = result.get("ruleId") if isinstance(result, dict) else None
                if not isinstance(rid, str) or not RULE_ID.match(rid):
                    problems.append("sarif ruleId is not SAMPLE-RULE-NNN")
    return problems


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def scenario_last_offset(scenario_id: str, scenario_dir: Path = SCENARIO_DIR) -> int:
    """Largest ``t_offset_seconds`` of a scenario file (the shortest advance that emits it all)."""
    data = load_json(scenario_dir / f"{scenario_id}.json")
    return max(int(s["t_offset_seconds"]) for s in data["steps"])


def parse_api_url(value: str) -> str:
    """Validate ``--api-url``: plain http on a loopback host only. Returns it without a slash."""
    parts = urlsplit(value)
    if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("--api-url must be http://127.0.0.1:<port> or http://localhost:<port>")
    if parts.port is None or parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError("--api-url must be only scheme, loopback host and port")
    return f"http://{parts.hostname}:{parts.port}"


def scenario_sensors(scenario_id: str, scenario_dir: Path = SCENARIO_DIR) -> set[tuple[str, str]]:
    """``(sensor_ref, sensor_type)`` pairs a scenario file emits. Raises OSError/ValueError."""
    data = load_json(scenario_dir / f"{scenario_id}.json")
    return {(str(s["sensor_ref"]), str(s["sensor_type"])) for s in data["steps"]}


def _require(cond: bool, errors: list[str], message: str) -> None:
    if not cond:
        errors.append(message)


def validate_cloud_dataset(
    data: Mapping[str, Any],
    roles: Mapping[tuple[str, str], str],
    scans_dir: Path,
) -> list[str]:
    """Problems with the Cloud dataset. Empty means valid. ``roles`` maps (subject, tenant)."""
    errors: list[str] = []
    repos = {str(r.get("key")): r for r in data.get("repositories", [])}
    _require(3 <= len(repos) <= 5, errors, "cloud: need 3 to 5 repositories")
    names = [str(r.get("full_name")) for r in repos.values()]
    _require(len(set(names)) == len(names), errors, "cloud: duplicate repository full_name")
    for key, repo in repos.items():
        full_name = str(repo.get("full_name"))
        _require(bool(SAMPLE_REPO.match(full_name)), errors, f"cloud: {key}: name not sample-org/")
        _require(repo.get("provider_id") == "local_fixture", errors, f"cloud: {key}: provider")
        role = roles.get((str(repo.get("actor")), str(repo.get("tenant"))))
        _require(role in WRITER_ROLES, errors, f"cloud: {key}: actor cannot connect repositories")
    seen_files: set[str] = set()
    for entry in data.get("scan_imports", []):
        file_name = str(entry.get("file"))
        label = f"cloud: scan {file_name}"
        _require(entry.get("repository") in repos, errors, f"{label}: unknown repository")
        _require(entry.get("format") in SCAN_FORMATS, errors, f"{label}: unknown format")
        _require(entry.get("expect") in {"accepted", "rejected"}, errors, f"{label}: bad expect")
        _require(file_name not in seen_files, errors, f"{label}: listed twice")
        seen_files.add(file_name)
        repo = repos.get(str(entry.get("repository")), {})
        role = roles.get((str(entry.get("actor")), str(repo.get("tenant"))))
        _require(role in MEMBER_ROLES, errors, f"{label}: actor cannot import scans")
        path = scans_dir / file_name
        if not path.is_file():
            errors.append(f"{label}: file missing")
            continue
        text = path.read_text(encoding="utf-8")
        if find_forbidden_identifiers(text):
            errors.append(f"{label}: contains a real-world advisory identifier")
        try:
            payload = json.loads(text)
        except ValueError:
            errors.append(f"{label}: not valid JSON (send-able files must be JSON objects)")
            continue
        if entry.get("expect") == "accepted":
            errors.extend(
                f"{label}: {p}" for p in scan_identifier_problems(entry["format"], payload)
            )
    for assessment in data.get("assessments", []):
        _require(assessment.get("repository") in repos, errors, "cloud: assessment repository")
        for scan_file in assessment.get("scan_files", []):
            _require(
                scan_file in seen_files, errors, f"cloud: assessment uses unlisted {scan_file}"
            )
    for view in data.get("user_views", []):
        _require(
            (str(view.get("subject")), str(view.get("tenant"))) in roles,
            errors,
            f"cloud: view {view.get('subject')} has no membership in {view.get('tenant')}",
        )
        for key in view.get("expect_repositories", []):
            _require(key in repos, errors, f"cloud: view expects unknown repository {key}")
    return errors


def validate_home_dataset(
    data: Mapping[str, Any],
    roles: Mapping[tuple[str, str], str],
    scenario_dir: Path = SCENARIO_DIR,
) -> list[str]:
    """Problems with the Home dataset: synthetic only, simulated only, matches scenario files."""
    errors: list[str] = []
    _require(data.get("simulated") is True, errors, "home: dataset must declare simulated: true")
    households = {str(h.get("key")): h for h in data.get("households", [])}
    names = [str(h.get("name")) for h in households.values()]
    _require(len(set(names)) == len(names), errors, "home: duplicate household name")
    _require(len(households) <= 8, errors, "home: keep under the 10-household registry limit")
    for key, house in households.items():
        label = f"home: {key}"
        name = str(house.get("name"))
        _require(name.startswith("Sample "), errors, f"{label}: name must start with 'Sample '")
        _require(len(name) <= 60, errors, f"{label}: name longer than 60 characters")
        problem = personal_data_problem(name)
        _require(problem is None, errors, f"{label}: name {problem}")
        role = roles.get((str(house.get("actor")), str(house.get("tenant"))))
        _require(role in WRITER_ROLES, errors, f"{label}: actor cannot create households")
        _require(house.get("failure_mode") in FAILURE_MODES, errors, f"{label}: failure_mode")
        advance = house.get("advance_seconds")
        _require(
            isinstance(advance, int) and 1 <= advance <= MAX_ADVANCE_SECONDS,
            errors,
            f"{label}: advance_seconds out of range",
        )
        _require(isinstance(house.get("seed"), int), errors, f"{label}: seed must be an integer")
        try:
            last = scenario_last_offset(str(house.get("scenario_id")), scenario_dir)
            if isinstance(advance, int) and advance < last:
                errors.append(f"{label}: advance_seconds is shorter than the scenario ({last}s)")
        except (OSError, ValueError, KeyError):
            pass  # the unreadable-scenario error is reported just below
        try:
            expected = scenario_sensors(str(house.get("scenario_id")), scenario_dir)
        except (OSError, ValueError, KeyError):
            errors.append(f"{label}: scenario file missing or unreadable")
            continue
        declared = {(str(s.get("sensor_ref")), str(s.get("sensor_type"))) for s in house["sensors"]}
        _require(declared == expected, errors, f"{label}: sensors differ from scenario file")
    for view in data.get("user_views", []):
        _require(
            (str(view.get("subject")), str(view.get("tenant"))) in roles,
            errors,
            f"home: view {view.get('subject')} has no membership in {view.get('tenant')}",
        )
        for key in view.get("expect_households", []):
            _require(key in households, errors, f"home: view expects unknown household {key}")
    return errors


def validate_status_desk_dataset(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    components = data.get("components", [])
    _require(bool(components), errors, "status-desk: no components")
    for component in components:
        for field_name in ("component_id", "name", "status"):
            _require(
                isinstance(component.get(field_name), str),
                errors,
                f"status-desk: component missing {field_name}",
            )
    return errors


def derive_roles(memberships: Sequence[Any], tenants: Sequence[Any]) -> dict[tuple[str, str], str]:
    """``(subject, tenant_name) -> role`` from the seed constants."""
    names = {t.id: t.name for t in tenants}
    return {(m.subject, names[m.tenant_id]): m.role for m in memberships}


def write_reports(
    report: Any, out_dir: Path, flags: Mapping[str, object] | None = None
) -> tuple[Path, Path]:
    """Write ``sample-data-report.json`` and ``.md`` under ``out_dir``. Returns both paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data = report.to_dict(flags=flags)
    json_path = out_dir / REPORT_JSON
    md_path = out_dir / REPORT_MD
    json_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    counts = data["counts"]
    lines = [
        "# ZOGO sample data report",
        "",
        f"Overall: **{data['overall']}** (PASS {counts['PASS']}, FAIL {counts['FAIL']}, "
        f"SKIP {counts['SKIP']}). Generated {data['generated_at']}.",
        "",
        "A SKIP is not a pass. It means the record already existed or the API feature is not "
        "available; the reason says which.",
        "",
        "| Status | Step | Record | Reason |",
        "| --- | --- | --- | --- |",
    ]
    for r in data["results"]:
        reason = str(r["reason"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {r['status']} | {r['step']} | {r['name']} | {reason} |")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


# --------------------------------------------------------------------------- loader


@dataclass
class Loader:
    report: Any
    tenants: Mapping[str, str]  # tenant name -> id
    roles: Mapping[tuple[str, str], str]
    cloud: Mapping[str, Any] | None = None
    home: Mapping[str, Any] | None = None
    status_desk: Mapping[str, Any] | None = None
    base: str = dev.API_BASE + "/api/v1"
    out_dir: Path = OUT_DIR
    repo_ids: dict[str, str] = field(default_factory=dict)
    household_ids: dict[str, str] = field(default_factory=dict)
    import_ids: dict[str, str] = field(default_factory=dict)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)

    # -- transport

    def call(
        self,
        subject: str,
        tenant: str,
        app_id: str,
        method: str,
        path: str,
        *,
        body: object | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> Any:
        headers = {
            **dev.bearer(subject),
            "X-Zogo-App": app_id,
            "X-Zogo-Tenant": self.tenants[tenant],
            **(extra or {}),
        }
        return dev.http(method, self.base + path, headers=headers, body=body)

    def tally(self, app: str, status: str) -> None:
        bucket = self.counts.setdefault(app, {"PASS": 0, "FAIL": 0, "SKIP": 0})
        bucket[status] += 1

    def record(self, app: str, step: str, name: str, status: Any, reason: str) -> None:
        self.report.add(f"{app}:{step}", name, status, reason)
        self.tally(app, status.value)

    def ok(self, app: str, step: str, name: str, reason: str = "ok") -> None:
        self.record(app, step, name, dev.Status.PASS, reason)

    def fail(self, app: str, step: str, name: str, reason: str) -> None:
        self.record(app, step, name, dev.Status.FAIL, reason)

    def skip(self, app: str, step: str, name: str, reason: str) -> None:
        self.record(app, step, name, dev.Status.SKIP, reason)

    def outcome_of_error(self, app: str, step: str, name: str, response: Any) -> None:
        """A non-success reply: SKIP with the precise gap when the API says so, else FAIL."""
        code = response.error_code()
        text = f"HTTP {response.status} {code}"
        if response.status in GAP_STATUSES or code in GAP_CODES:
            self.skip(app, step, name, f"API feature not available ({text})")
        else:
            self.fail(app, step, name, text)

    # -- cloud

    def load_cloud(self) -> None:
        data = self.cloud
        if data is None:
            return
        app = "cloud"
        repos = {str(r["key"]): r for r in data["repositories"]}
        listed: dict[str, list[dict[str, Any]]] = {}

        def existing(tenant: str, actor: str) -> list[dict[str, Any]]:
            if tenant not in listed:
                resp = self.call(actor, tenant, "cloud", "GET", "/cloud/repositories")
                body = resp.json()
                listed[tenant] = body if resp.status == 200 and isinstance(body, list) else []
            return listed[tenant]

        for key, repo in repos.items():
            name = str(repo["full_name"])
            found = next(
                (r for r in existing(repo["tenant"], repo["actor"]) if r.get("full_name") == name),
                None,
            )
            if found is not None:
                self.repo_ids[key] = str(found["repository_id"])
                self.skip(app, "repository", name, "already present")
                continue
            body = {
                k: repo[k]
                for k in (
                    "provider_id",
                    "full_name",
                    "credential_ref",
                    "default_branch",
                    "criticality",
                )
            }
            resp = self.call(
                repo["actor"], repo["tenant"], "cloud", "POST", "/cloud/repositories", body=body
            )
            created = resp.json()
            if resp.status == 201 and isinstance(created, dict):
                self.repo_ids[key] = str(created["repository_id"])
                self.ok(app, "repository", name, f"created in {repo['tenant']} by {repo['actor']}")
            elif resp.error_code() == "repository_already_connected":
                self.skip(
                    app,
                    "repository",
                    name,
                    "already connected (HTTP 4xx repository_already_connected)",
                )
            else:
                self.outcome_of_error(app, "repository", name, resp)
        self._cloud_scans(data, repos)
        self._cloud_assessments(data, repos)

    def _cloud_scans(self, data: Mapping[str, Any], repos: Mapping[str, Any]) -> None:
        app = "cloud"
        scans_dir = SAMPLE_DIR / "cloud"
        for entry in data["scan_imports"]:
            file_name = str(entry["file"])
            repo = repos[entry["repository"]]
            repo_id = self.repo_ids.get(entry["repository"])
            if repo_id is None:
                self.skip(app, "scan-import", file_name, "repository was not created or found")
                continue
            payload = load_json(scans_dir / file_name)
            path = f"/cloud/repositories/{repo_id}/scan-imports"
            checksum = canonical_checksum(payload)
            listing = self.call(entry["actor"], repo["tenant"], "cloud", "GET", path)
            rows = listing.json() if listing.status == 200 else []
            known = {
                str(r.get("checksum")): str(r.get("import_id")) for r in rows if isinstance(r, dict)
            }
            if entry["expect"] == "accepted" and checksum in known:
                self.import_ids[file_name] = known[checksum]
                self.skip(app, "scan-import", file_name, "already imported (checksum match)")
                continue
            resp = self.call(
                entry["actor"],
                repo["tenant"],
                "cloud",
                "POST",
                f"{path}?format_name={quote(str(entry['format']))}",
                body=payload,
            )
            data_out = resp.json()
            if entry["expect"] == "rejected":
                if resp.status == 422 and resp.error_code() == "validation_error":
                    self.ok(
                        app, "scan-import", file_name, "rejected as intended (422 validation_error)"
                    )
                else:
                    self.fail(
                        app,
                        "scan-import",
                        file_name,
                        f"expected 422 validation_error, got HTTP {resp.status}",
                    )
            elif resp.status == 201 and isinstance(data_out, dict):
                self.import_ids[file_name] = str(data_out["import_id"])
                self.ok(
                    app,
                    "scan-import",
                    file_name,
                    f"{entry['format']}, {data_out.get('result_count')} results",
                )
            else:
                self.outcome_of_error(app, "scan-import", file_name, resp)

    def _cloud_assessments(self, data: Mapping[str, Any], repos: Mapping[str, Any]) -> None:
        app = "cloud"
        for item in data.get("assessments", []):
            name = f"assessment {item['repository']}"
            repo_id = self.repo_ids.get(item["repository"])
            ids = [self.import_ids[f] for f in item["scan_files"] if f in self.import_ids]
            if repo_id is None or len(ids) != len(item["scan_files"]):
                self.skip(app, "assessment", name, "repository or scan imports are missing")
                continue
            repo = repos[item["repository"]]
            key = idempotency_key(app, "assessment", item["repository"])
            resp = self.call(
                item["actor"],
                repo["tenant"],
                "cloud",
                "POST",
                f"/cloud/repositories/{repo_id}/assessments",
                body={"scan_import_ids": ids},
                extra={"Idempotency-Key": key},
            )
            if resp.status == 201:
                self.ok(app, "assessment", name, f"started from {len(ids)} scan imports")
            elif resp.status == 200 and resp.headers.get("idempotent-replay") == "true":
                self.skip(app, "assessment", name, "already created (Idempotent-Replay)")
            else:
                self.outcome_of_error(app, "assessment", name, resp)

    def views_cloud(self) -> None:
        data = self.cloud
        if data is None:
            return
        repos = {str(r["key"]): r for r in data["repositories"]}
        for view in data.get("user_views", []):
            who = f"{view['subject']}@{view['tenant']}"
            resp = self.call(view["subject"], view["tenant"], "cloud", "GET", "/cloud/repositories")
            rows = resp.json()
            if resp.status != 200 or not isinstance(rows, list):
                self.fail("cloud", "view", who, f"HTTP {resp.status} {resp.error_code()}")
                continue
            have = {str(r.get("full_name")) for r in rows}
            want = {str(repos[k]["full_name"]) for k in view["expect_repositories"]}
            sample_seen = {n for n in have if n.startswith("sample-org")}
            if sample_seen == want:
                self.ok("cloud", "view", who, f"{len(want)} sample repositories visible")
            else:
                self.fail(
                    "cloud",
                    "view",
                    who,
                    f"expected {len(want)} sample repositories, saw {len(sample_seen)}",
                )

    # -- home

    def load_home(self) -> None:
        data = self.home
        if data is None:
            return
        app = "home"
        state = self._read_state()
        sims: dict[str, str] = state.setdefault("simulations", {})
        by_tenant: dict[str, list[dict[str, Any]]] = {}
        for house in data["households"]:
            tenant, actor, name = house["tenant"], house["actor"], str(house["name"])
            if tenant not in by_tenant:
                listing = self.call(actor, tenant, "home", "GET", "/home/households")
                body = listing.json()
                rows = (
                    body.get("households", [])
                    if listing.status == 200 and isinstance(body, dict)
                    else []
                )
                by_tenant[tenant] = rows
            found = next((r for r in by_tenant[tenant] if r.get("name") == name), None)
            if found is not None:
                self.household_ids[house["key"]] = str(found["household_id"])
                if found.get("simulation_mode") is True:
                    self.skip(app, "household", name, "already present with a simulation started")
                    continue
                self.skip(app, "household", name, "already present, starting its simulation")
                household_id = str(found["household_id"])
            else:
                resp = self.call(
                    actor,
                    tenant,
                    "home",
                    "POST",
                    "/home/households",
                    body={
                        "name": name,
                        "timezone": house["timezone"],
                        "region_code": house["region_code"],
                    },
                )
                created = resp.json()
                if resp.status != 201 or not isinstance(created, dict):
                    self.outcome_of_error(app, "household", name, resp)
                    continue
                household_id = str(created["household_id"])
                self.household_ids[house["key"]] = household_id
                self.ok(app, "household", name, f"created in {tenant} by {actor}")
            sim_id = self._home_simulation(house, household_id)
            if sim_id is not None:
                sims[house["key"]] = sim_id
                self._write_state(state)

    def _home_simulation(self, house: Mapping[str, Any], household_id: str) -> str | None:
        app, name = "home", str(house["name"])
        tenant, actor = house["tenant"], house["actor"]
        resp = self.call(
            actor,
            tenant,
            "home",
            "POST",
            f"/home/households/{household_id}/simulations",
            body={
                "scenario_id": house["scenario_id"],
                "seed": house["seed"],
                "failure_mode": house["failure_mode"],
                "auto_advance": False,
            },
        )
        sim = resp.json()
        if resp.status != 201 or not isinstance(sim, dict):
            self.outcome_of_error(app, "simulation", name, resp)
            return None
        sim_id = str(sim["simulation_id"])
        label = f"{name} [{house['scenario_id']}]"
        self.ok(app, "simulation", label, "SIMULATED scenario started")
        adv = self.call(
            actor,
            tenant,
            "home",
            "POST",
            f"/home/simulations/{sim_id}/advance",
            body={"seconds": house["advance_seconds"]},
        )
        out = adv.json()
        if adv.status == 200 and isinstance(out, dict):
            incidents = out.get("incident_ids") or []
            self.ok(
                app,
                "advance",
                label,
                f"{out.get('emitted')} simulated readings, {len(incidents)} incidents",
            )
        else:
            self.outcome_of_error(app, "advance", label, adv)
            return sim_id
        status = self.call(
            actor, tenant, "home", "GET", f"/home/households/{household_id}/sensor-status"
        )
        body = status.json()
        if status.status == 200 and isinstance(body, dict):
            got = {str(s.get("sensor_type")) for s in body.get("sensors", [])}
            want = {str(s["sensor_type"]) for s in house["sensors"]}
            all_sim = all(s.get("simulated") is True for s in body.get("sensors", []))
            if got == want and all_sim:
                self.ok(
                    app, "sensors", label, f"{len(want)} simulated sensors match the scenario file"
                )
            else:
                self.fail(
                    app,
                    "sensors",
                    label,
                    f"sensor types differ or not all simulated (got {len(got)}, want {len(want)})",
                )
        else:
            self.outcome_of_error(app, "sensors", label, status)
        return sim_id

    def views_home(self) -> None:
        data = self.home
        if data is None:
            return
        houses = {str(h["key"]): h for h in data["households"]}
        for view in data.get("user_views", []):
            who = f"{view['subject']}@{view['tenant']}"
            resp = self.call(view["subject"], view["tenant"], "home", "GET", "/home/households")
            body = resp.json()
            if resp.status != 200 or not isinstance(body, dict):
                self.fail("home", "view", who, f"HTTP {resp.status} {resp.error_code()}")
                continue
            have = {str(r.get("name")) for r in body.get("households", [])}
            sample_seen = {n for n in have if n.startswith("Sample ")}
            want = {str(houses[k]["name"]) for k in view["expect_households"]}
            if sample_seen == want:
                kind = (
                    "empty-state view, 0 sample households"
                    if not want
                    else f"{len(want)} sample households visible"
                )
                self.ok("home", "view", who, kind)
            else:
                self.fail(
                    "home",
                    "view",
                    who,
                    f"expected {len(want)} sample households, saw {len(sample_seen)}",
                )

    # -- status desk

    def load_status_desk(self) -> None:
        data = self.status_desk
        if data is None:
            return
        probe = data["probe"]
        resp = self.call(probe["subject"], probe["tenant"], "status_desk", "GET", probe["path"])
        body = resp.json()
        if resp.status == 200 and isinstance(body, dict):
            got = {(str(c.get("name")), str(c.get("status"))) for c in body.get("components", [])}
            want = {(c["name"], c["status"]) for c in data["components"]}
            if got == want:
                self.ok(
                    "status-desk",
                    "components",
                    "components",
                    f"{len(want)} components match the dataset",
                )
            else:
                self.fail(
                    "status-desk", "components", "components", "API components differ from dataset"
                )
        else:
            self.outcome_of_error(
                "status-desk",
                "components",
                "components",
                resp,
            )
        # The seed installs Status Desk for tenant_alpha only; the other tenant must be refused.
        view = data["empty_view"]
        refused = self.call(view["subject"], view["tenant"], "status_desk", "GET", probe["path"])
        if refused.status == 404 and refused.error_code() == "not_found":
            self.ok(
                "status-desk",
                "view",
                "not-installed view",
                f"{view['tenant']} is refused (404 not_found)",
            )
        else:
            self.fail(
                "status-desk",
                "view",
                "not-installed view",
                f"expected 404 not_found, got HTTP {refused.status} {refused.error_code()}",
            )

    # -- negative checks

    def negative_checks(self) -> None:
        step = "isolation"
        app = "cross-tenant"
        alpha, beta = "tenant_alpha", "tenant_beta"
        resp = self.call("carol", alpha, "cloud", "GET", "/cloud/repositories")
        if resp.status == 403 and resp.error_code() == "tenant_not_permitted":
            self.ok(
                app, step, "carol selecting tenant_alpha is refused", "403 tenant_not_permitted"
            )
        else:
            self.fail(
                app,
                step,
                "carol selecting tenant_alpha is refused",
                f"HTTP {resp.status} {resp.error_code()}",
            )
        if self.cloud is not None:
            self._cloud_isolation(alpha, beta)
        if self.home is not None:
            self._home_isolation(alpha, beta)

    def _cloud_isolation(self, alpha: str, beta: str) -> None:
        app, step = "cross-tenant", "isolation"
        if self.cloud is None:
            return
        alpha_names = {
            str(r["full_name"]) for r in self.cloud["repositories"] if r["tenant"] == alpha
        }
        mine = self.call("carol", beta, "cloud", "GET", "/cloud/repositories")
        rows = mine.json()
        if mine.status != 200 or not isinstance(rows, list):
            self.fail(app, step, "carol repository list", f"HTTP {mine.status} {mine.error_code()}")
            return
        leaked = alpha_names & {str(r.get("full_name")) for r in rows}
        name = "carol does not see tenant_alpha sample repositories"
        if leaked:
            self.fail(app, step, name, f"{len(leaked)} alpha repositories visible to carol")
        elif not any(
            self.repo_ids.get(str(r["key"]))
            for r in self.cloud["repositories"]
            if r["tenant"] == alpha
        ):
            self.skip(app, step, name, "no alpha sample repositories exist to compare against")
        else:
            self.ok(app, step, name, f"0 of {len(alpha_names)} alpha repositories visible")
        for r in self.cloud["repositories"]:
            if r["tenant"] != alpha or r["key"] not in self.repo_ids:
                continue
            probe = self.call(
                "carol", beta, "cloud", "GET", f"/cloud/repositories/{self.repo_ids[r['key']]}"
            )
            label = f"carol GET alpha repository {r['key']} is 404"
            if probe.status == 404:
                self.ok(app, step, label, "404 not_found")
            else:
                self.fail(app, step, label, f"HTTP {probe.status} {probe.error_code()}")
        alice_findings = self.call("alice", alpha, "cloud", "GET", "/cloud/findings")
        carol_findings = self.call("carol", beta, "cloud", "GET", "/cloud/findings")
        a, c = alice_findings.json(), carol_findings.json()
        if isinstance(a, list) and isinstance(c, list):
            overlap = {str(x.get("finding_id")) for x in a} & {str(x.get("finding_id")) for x in c}
            label = "carol findings share no ids with alice findings"
            if overlap:
                self.fail(app, step, label, f"{len(overlap)} shared finding ids")
            elif not a:
                self.skip(app, step, label, "alice has no findings to compare against")
            else:
                self.ok(app, step, label, f"alice sees {len(a)}, carol sees {len(c)}, none shared")
        else:
            self.fail(app, step, "findings isolation", "findings list unreadable")

    def _home_isolation(self, alpha: str, beta: str) -> None:
        app, step = "cross-tenant", "isolation"
        if self.home is None:
            return
        alpha_names = {str(h["name"]) for h in self.home["households"] if h["tenant"] == alpha}
        resp = self.call("carol", beta, "home", "GET", "/home/households")
        body = resp.json()
        name = "carol does not see tenant_alpha sample households"
        if resp.status != 200 or not isinstance(body, dict):
            self.fail(app, step, name, f"HTTP {resp.status} {resp.error_code()}")
            return
        leaked = alpha_names & {str(r.get("name")) for r in body.get("households", [])}
        if leaked:
            self.fail(app, step, name, f"{len(leaked)} alpha households visible to carol")
        elif not self.household_ids:
            self.skip(app, step, name, "no alpha sample households exist to compare against")
        else:
            self.ok(app, step, name, f"0 of {len(alpha_names)} alpha households visible")
        for h in self.home["households"]:
            if h["tenant"] != alpha or h["key"] not in self.household_ids:
                continue
            probe = self.call(
                "carol",
                beta,
                "home",
                "GET",
                f"/home/households/{self.household_ids[h['key']]}/sensor-status",
            )
            label = f"carol GET alpha household {h['key']} is 404"
            if probe.status == 404:
                self.ok(app, step, label, "404 not_found")
            else:
                self.fail(app, step, label, f"HTTP {probe.status} {probe.error_code()}")
            break  # one probe per run is enough; the list check above covers the rest

    # -- reset

    def reset(self) -> None:
        state = self._read_state()
        sims: dict[str, str] = state.get("simulations", {})
        houses = {str(h["key"]): h for h in (self.home or {}).get("households", [])}
        for key, sim_id in sorted(sims.items()):
            house = houses.get(key)
            if house is None:
                self.skip("home", "reset", key, "household key not in the dataset; left alone")
                continue
            resp = self.call(
                house["actor"], house["tenant"], "home", "POST", f"/home/simulations/{sim_id}/stop"
            )
            if resp.status == 200:
                self.ok("home", "reset", f"simulation {house['name']}", "stopped")
            elif resp.status == 404:
                self.skip(
                    "home",
                    "reset",
                    f"simulation {house['name']}",
                    "not found (API restarted, in-memory state is gone)",
                )
            else:
                self.outcome_of_error("home", "reset", f"simulation {house['name']}", resp)
        if sims:
            state["simulations"] = {}
            self._write_state(state)
        no_delete = (
            "the API has no delete endpoint for this record type. Stores are in-memory: "
            "restart the API to clear them, or use scripts/reset_test_database.py on a "
            "disposable database."
        )
        if self.cloud is not None:
            for kind in ("repositories", "scan imports", "assessments and findings"):
                self.skip("cloud", "reset", kind, no_delete)
        if self.home is not None:
            for kind in ("households", "sensors and readings", "incidents"):
                self.skip("home", "reset", kind, no_delete)
        if self.status_desk is not None:
            self.skip("status-desk", "reset", "components", "nothing is loaded for Status Desk")

    # -- state file (stop-simulation ids only; no secrets)

    def _read_state(self) -> dict[str, Any]:
        path = self.out_dir / STATE_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("api_base") != self.base:
            return {}  # ids from another API instance mean nothing here
        return data

    def _write_state(self, state: Mapping[str, Any]) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / STATE_FILE).write_text(
            json.dumps({**state, "api_base": self.base}, indent=2) + "\n", encoding="utf-8"
        )


# --------------------------------------------------------------------------- command line


def parse_only(value: str) -> list[str]:
    """``--only cloud,home`` to a validated list. Raises ValueError on an unknown name."""
    chosen = [part.strip() for part in value.split(",") if part.strip()]
    unknown = [c for c in chosen if c not in APPS]
    if unknown or not chosen:
        raise ValueError("--only must be a comma list of: " + ", ".join(APPS))
    return chosen


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="load_sample_data.py",
        description="Load config/sample-data through the HTTP API (local or test only).",
    )
    parser.add_argument("--only", default=",".join(APPS), help="comma list: cloud,home,status-desk")
    parser.add_argument(
        "--reset", action="store_true", help="remove sample records where the API allows"
    )
    parser.add_argument(
        "--api-url", default=dev.API_BASE, help="loopback API origin (default %(default)s)"
    )
    return parser


def run(args: argparse.Namespace) -> int:
    from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
    from platform_core.seed import constants as seed

    try:
        selected = parse_only(args.only)
        api_origin = parse_api_url(args.api_url)
    except ValueError as error:
        print(f"argument error: {error}", file=sys.stderr)
        return EXIT_PRECONDITION
    warn_if_skip_ignored("load_sample_data")
    load_project_dotenv(ROOT)
    secrets = dev.collect_secrets(os.environ)
    report = dev.Report(secrets=secrets, live=True)
    flags = {"only": selected, "reset": bool(args.reset)}
    refusal = gate(os.environ)
    if refusal:
        report.failed("gate", "environment", refusal)
        return EXIT_PRECONDITION
    report.passed("gate", "environment", f"ZOGO_ENV={os.environ['ZOGO_ENV']}")
    roles = derive_roles(seed.MEMBERSHIPS, seed.TENANTS)
    tenants = {t.name: str(t.id) for t in seed.TENANTS}
    datasets: dict[str, Mapping[str, Any]] = {}
    errors: list[str] = []
    try:
        if "cloud" in selected:
            datasets["cloud"] = load_json(SAMPLE_DIR / "cloud" / "dataset.json")
            errors += validate_cloud_dataset(datasets["cloud"], roles, SAMPLE_DIR / "cloud")
        if "home" in selected:
            datasets["home"] = load_json(SAMPLE_DIR / "home" / "dataset.json")
            errors += validate_home_dataset(datasets["home"], roles)
        if "status-desk" in selected:
            datasets["status-desk"] = load_json(SAMPLE_DIR / "status-desk" / "dataset.json")
            errors += validate_status_desk_dataset(datasets["status-desk"])
    except (OSError, ValueError) as error:
        errors.append(f"dataset unreadable ({type(error).__name__})")
    if errors:
        for message in errors:
            report.failed("dataset", "validation", message)
        write_reports(report, OUT_DIR, flags)
        return EXIT_PRECONDITION
    report.passed("dataset", "validation", "all selected datasets are valid and synthetic")
    try:
        health_status = dev.http("GET", api_origin + "/api/v1/health", timeout=5).status
    except OSError:
        health_status = 0
    if health_status != 200:
        report.failed(
            "preflight",
            "api reachable",
            f"GET {api_origin}/api/v1/health gave HTTP {health_status}; run `pnpm dev` first",
        )
        write_reports(report, OUT_DIR, flags)
        return EXIT_PRECONDITION
    report.passed("preflight", "api reachable", "GET /api/v1/health 200")
    loader = Loader(
        report,
        tenants,
        roles,
        cloud=datasets.get("cloud"),
        home=datasets.get("home"),
        status_desk=datasets.get("status-desk"),
        base=api_origin + "/api/v1",
    )
    try:
        if args.reset:
            loader.reset()
        else:
            loader.load_cloud()
            loader.load_home()
            loader.load_status_desk()
            loader.views_cloud()
            loader.views_home()
            loader.negative_checks()
    except Exception as error:  # noqa: BLE001  (report, then exit 1)
        report.failed("run", "unexpected error", type(error).__name__)
    leaked = [n for r in report.results for n in dev.scan_for_secrets(r.reason, secrets)]
    if leaked:
        report.failed(
            "report",
            "no secret values in report",
            "found (names only): " + ", ".join(sorted(set(leaked))),
        )
    write_reports(report, OUT_DIR, flags)
    counts = report.counts()
    print(
        f"\nPASS {counts['PASS']}  FAIL {counts['FAIL']}  SKIP {counts['SKIP']}  "
        f"-> {'FAIL' if report.exit_code else 'PASS'}"
    )
    for app, bucket in sorted(loader.counts.items()):
        print(f"  {app}: PASS {bucket['PASS']}  FAIL {bucket['FAIL']}  SKIP {bucket['SKIP']}")
    print("Report: build/dev/sample-data-report.md and build/dev/sample-data-report.json")
    code: int = report.exit_code
    return code


def main(argv: Sequence[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
