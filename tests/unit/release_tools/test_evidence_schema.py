"""Unit tests for scripts.zogo_release.evidence.schema (task 1.2)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from scripts.zogo_release.evidence import schema as schema_mod
from scripts.zogo_release.evidence.schema import (
    MALFORMED_PREFIX,
    SCHEMA_NAMES,
    exit_for,
    validate,
    validate_file,
)
from scripts.zogo_release.exitcodes import Exit

SHA = "a" * 40
SHA256 = "b" * 64
TS = "2025-01-02T03:04:05Z"


def _run() -> dict[str, Any]:
    return {
        "run_id": "r1",
        "environment": "ci_linux",
        "tested_commit_sha": SHA,
        "started_at": TS,
        "finished_at": TS,
        "tests_executed": 3,
        "tests_passed": 2,
        "tests_failed": 0,
        "tests_skipped": 1,
        "result": "passed",
        "artifact": {
            "path": "docs/evidence/artifacts/Z-001/r1.xml",
            "sha256": SHA256,
            "companions": [
                {"role": "injection_summary", "path": "x.json", "sha256": SHA256},
            ],
        },
    }


def _identity() -> dict[str, str]:
    return {"issuer": "https://issuer.example", "subject": "user-1"}


VALID: dict[str, dict[str, Any]] = {
    "evidence-entry": {
        "schema_version": 1,
        "id": "Z-001",
        "title": "Clean clone",
        "required": True,
        "evidence_kinds": ["automated_test"],
        "test_ids": ["a::b", "a::c"],
        "runs": [_run()],
        "simulated_scope": ["provider_stub"],
        "limitations": [],
        "claim_level": None,
        "storage_isolation_level": "adapter_prefix_only",
    },
    "conformance-report": {
        "schema_version": 1,
        "generated_at": TS,
        "commit_sha": SHA,
        "rows": [
            {
                "adapter_kind": "storage",
                "implementation_id": "fake",
                "mode": "fake",
                "cases_total": 3,
                "cases_passed": 2,
                "cases_failed": 0,
                "cases_skipped": 1,
                "skip_reasons": ["zogo-live-skip: no credentials"],
            }
        ],
    },
    "transcript": {
        "schema_version": 1,
        "platform": "linux",
        "commit_sha": SHA,
        "docker_on_path": False,
        "tool_versions": {"python": "3.12", "node": "20", "pnpm": "9", "uv": "0.5", "psql": "15"},
        "steps": [
            {
                "step_id": "install_js",
                "command": "pnpm install --frozen-lockfile",
                "started_at": TS,
                "finished_at": TS,
                "exit_code": 0,
                "output_tail": ["done"],
            }
        ],
    },
    "hosted-run": {
        "schema_version": 1,
        "app_id": "status_desk",
        "frontend_url": "https://web.example.com",
        "api_url": "https://api.example.com",
        "run_at": TS,
        "deployed_sha": SHA,
        "deployed_sha_source": "operator_asserted",
        "checks": [{"id": "health", "result": "passed", "http_status": 200, "latency_ms": 12.5}],
        "cold_start_ms": 900,
        "warmup_requests": 2,
        "p95_ms": 120,
        "other_app_hosts_contacted": 0,
        "requests_sent": 10,
        "request_log_sha256": SHA256,
        "mission": {
            "mission_id": "m1",
            "state": "completed",
            "tool_invocations_succeeded": 1,
            "agent_run": {"provider_id": "p", "outcome": "ok"},
            "verification_checks": [{"id": "readback", "result": "passed"}],
            "requester_identity_key": _identity(),
            "approver_identity_key": _identity(),
            "approval_ttl_seconds": 300,
        },
        "result": "passed",
        "storage_isolation_level": "provider_prefix_scoped",
    },
    "check-report": {
        "schema_version": 1,
        "tool": "check_claims",
        "checks": [{"id": "c1", "result": "skipped"}],
    },
    "reuse-proof": {
        "schema_version": 1,
        "app_id": "status_desk",
        "baselines": [
            {"sha": SHA, "date": "2025-01-02", "reason": "initial", "category": "initial"}
        ],
        "guard_runs": [{"run_at": TS, "head_sha": SHA, "exit_code": 0, "changed_file_count": 4}],
        "changed_file_count": 4,
    },
}


def _mutated(name: str, mutate: Any) -> dict[str, Any]:
    doc = copy.deepcopy(VALID[name])
    mutate(doc)
    return doc


def test_schema_names_cover_all_valid_examples() -> None:
    assert set(SCHEMA_NAMES) == set(VALID)


@pytest.mark.parametrize("name", sorted(VALID))
def test_schema_valid_document_has_no_findings(name: str) -> None:
    assert validate(VALID[name], name) == []
    assert exit_for(validate(VALID[name], name)) == Exit.OK


@pytest.mark.parametrize("name", sorted(VALID))
def test_schema_unknown_top_level_field_rejected(name: str) -> None:
    doc = _mutated(name, lambda d: d.__setitem__("surprise", 1))
    findings = validate(doc, name)
    assert findings and "surprise" in findings[0]
    assert exit_for(findings) == Exit.FAILED


@pytest.mark.parametrize("name", sorted(VALID))
def test_schema_missing_required_field_rejected(name: str) -> None:
    doc = _mutated(name, lambda d: d.pop("schema_version"))
    assert validate(doc, name)


@pytest.mark.parametrize("name", sorted(VALID))
def test_schema_non_object_rejected(name: str) -> None:
    assert validate([], name)


def test_schema_evidence_entry_bad_acceptance_id() -> None:
    for bad in ("Z-016", "Z-000", "z-001", "DOD-12", "DOD-00", "Z-0011"):
        doc = _mutated("evidence-entry", lambda d, b=bad: d.__setitem__("id", b))
        assert validate(doc, "evidence-entry"), bad
    for good in ("Z-015", "DOD-11", "DOD-09"):
        doc = _mutated("evidence-entry", lambda d, g=good: d.__setitem__("id", g))
        assert validate(doc, "evidence-entry") == [], good


def test_schema_evidence_entry_unknown_field_in_nested_artifact() -> None:
    doc = _mutated("evidence-entry", lambda d: d["runs"][0]["artifact"].__setitem__("extra", 1))
    findings = validate(doc, "evidence-entry")
    assert findings and "extra" in findings[0]


def test_schema_evidence_entry_companion_role_and_optional_fields() -> None:
    doc = _mutated(
        "evidence-entry",
        lambda d: d["runs"][0]["artifact"]["companions"][0].__setitem__("role", "other"),
    )
    assert validate(doc, "evidence-entry")
    optional = _mutated("evidence-entry", lambda d: d.pop("storage_isolation_level"))
    assert validate(optional, "evidence-entry") == []
    bad_level = _mutated("evidence-entry", lambda d: d.__setitem__("storage_isolation_level", "x"))
    assert validate(bad_level, "evidence-entry")


def test_schema_evidence_entry_semantic_rules() -> None:
    unsorted = _mutated("evidence-entry", lambda d: d.__setitem__("test_ids", ["b", "a"]))
    assert any("sorted" in f for f in validate(unsorted, "evidence-entry"))
    empty = _mutated("evidence-entry", lambda d: d.__setitem__("test_ids", []))
    assert any("automated_test" in f for f in validate(empty, "evidence-entry"))
    wrong_sum = _mutated("evidence-entry", lambda d: d["runs"][0].__setitem__("tests_executed", 9))
    assert any("tests_executed" in f for f in validate(wrong_sum, "evidence-entry"))


def test_schema_evidence_entry_bad_sha_and_timestamp() -> None:
    sha = _mutated("evidence-entry", lambda d: d["runs"][0].__setitem__("tested_commit_sha", "xyz"))
    assert validate(sha, "evidence-entry")
    ts = _mutated("evidence-entry", lambda d: d["runs"][0].__setitem__("started_at", "yesterday"))
    assert validate(ts, "evidence-entry")


def test_schema_conformance_semantic_rules() -> None:
    total = _mutated("conformance-report", lambda d: d["rows"][0].__setitem__("cases_total", 5))
    assert any("cases_total" in f for f in validate(total, "conformance-report"))
    reasons = _mutated("conformance-report", lambda d: d["rows"][0].__setitem__("skip_reasons", []))
    assert any("skip_reasons" in f for f in validate(reasons, "conformance-report"))
    mode = _mutated("conformance-report", lambda d: d["rows"][0].__setitem__("mode", "prod"))
    assert validate(mode, "conformance-report")


def test_schema_transcript_invalid_cases() -> None:
    platform = _mutated("transcript", lambda d: d.__setitem__("platform", "darwin"))
    assert validate(platform, "transcript")
    tail = _mutated("transcript", lambda d: d["steps"][0].__setitem__("output_tail", ["x"] * 201))
    assert validate(tail, "transcript")
    tools = _mutated("transcript", lambda d: d["tool_versions"].pop("psql"))
    assert validate(tools, "transcript")


def test_schema_hosted_run_invalid_cases() -> None:
    other = _mutated("hosted-run", lambda d: d.__setitem__("other_app_hosts_contacted", 1))
    assert validate(other, "hosted-run")
    source = _mutated("hosted-run", lambda d: d.__setitem__("deployed_sha_source", "script"))
    assert validate(source, "hosted-run")
    url = _mutated("hosted-run", lambda d: d.__setitem__("api_url", "ftp://x"))
    assert validate(url, "hosted-run")
    ident = _mutated("hosted-run", lambda d: d["mission"]["requester_identity_key"].pop("issuer"))
    assert validate(ident, "hosted-run")
    optional = _mutated("hosted-run", lambda d: d.pop("storage_isolation_level"))
    assert validate(optional, "hosted-run") == []


def test_schema_check_report_invalid_cases() -> None:
    result = _mutated("check-report", lambda d: d["checks"][0].__setitem__("result", "maybe"))
    assert validate(result, "check-report")
    nested = _mutated("check-report", lambda d: d["checks"][0].__setitem__("note", "x"))
    assert validate(nested, "check-report")


def test_schema_reuse_proof_invalid_cases() -> None:
    category = _mutated("reuse-proof", lambda d: d["baselines"][0].__setitem__("category", "x"))
    assert validate(category, "reuse-proof")
    empty = _mutated("reuse-proof", lambda d: d.__setitem__("baselines", []))
    assert validate(empty, "reuse-proof")
    code = _mutated("reuse-proof", lambda d: d["guard_runs"][0].__setitem__("exit_code", 3))
    assert validate(code, "reuse-proof")
    app = _mutated("reuse-proof", lambda d: d.__setitem__("app_id", "Bad-App"))
    assert validate(app, "reuse-proof")


def test_schema_unknown_name_is_malformed_exit_2() -> None:
    findings = validate({}, "nope")
    assert findings[0].startswith(MALFORMED_PREFIX)
    assert exit_for(findings) == Exit.USAGE


def test_schema_unreadable_schema_file_is_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(schema_mod, "SCHEMA_DIR", tmp_path)
    assert validate({}, "check-report")[0].startswith(MALFORMED_PREFIX)
    (tmp_path / "check-report.schema.json").write_text("{not json", encoding="utf-8")
    assert validate({}, "check-report")[0].startswith(MALFORMED_PREFIX)
    (tmp_path / "check-report.schema.json").write_text('{"type": 5}', encoding="utf-8")
    findings = validate({}, "check-report")
    assert findings[0].startswith(MALFORMED_PREFIX)
    assert exit_for(findings) == Exit.USAGE


def test_schema_validate_file(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps(VALID["check-report"]), encoding="utf-8")
    assert validate_file(good, "check-report") == []
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    findings = validate_file(bad, "check-report")
    assert exit_for(findings) == Exit.USAGE
    missing = validate_file(tmp_path / "missing.json", "check-report")
    assert exit_for(missing) == Exit.USAGE
