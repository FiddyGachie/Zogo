from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from scripts.zogo_release.evidence import schema as schema_module
from scripts.zogo_release.evidence.schema import (
    MALFORMED_PREFIX,
    SCHEMA_NAMES,
    exit_for,
    validate,
    validate_file,
)
from scripts.zogo_release.exitcodes import Exit
from scripts.zogo_release.jsonio import write_json

SHA = "3fa9c1d0e5b64c4f8d0b1f0f9a1d2c3b4e5f6a7b"
DIGEST = "a" * 64
TS = "2026-03-01T10:15:00Z"


def _evidence_entry() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": "Z-004",
        "title": "Mission durability",
        "required": True,
        "evidence_kinds": ["automated_test", "ci_job"],
        "test_ids": ["tests.integration.test_restart_resume::test_kill_running[cloud]"],
        "runs": [
            {
                "run_id": f"20260301T101500Z-ci_linux-{SHA[:7]}",
                "environment": "ci_linux",
                "tested_commit_sha": SHA,
                "started_at": "2026-03-01T10:12:00Z",
                "finished_at": TS,
                "tests_executed": 12,
                "tests_passed": 12,
                "tests_failed": 0,
                "tests_skipped": 0,
                "result": "passed",
                "artifact": {
                    "path": "docs/evidence/artifacts/Z-004/x.xml",
                    "sha256": DIGEST,
                    "companions": [
                        {"role": "injection_summary", "path": "docs/evidence/a.json", "sha256": DIGEST}
                    ],
                },
            }
        ],
        "simulated_scope": ["model_responses"],
        "limitations": ["Restart tests use FakeRuntime."],
        "claim_level": None,
        "storage_isolation_level": "adapter_prefix_only",
    }


def _conformance() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": TS,
        "commit_sha": SHA,
        "rows": [
            {
                "adapter_kind": "storage",
                "implementation_id": "s3_stub",
                "mode": "stub",
                "cases_total": 11,
                "cases_passed": 10,
                "cases_failed": 0,
                "cases_skipped": 1,
                "skip_reasons": ["zogo-live-skip: no credentials"],
            }
        ],
    }


def _transcript() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "platform": "win32",
        "commit_sha": SHA,
        "docker_on_path": False,
        "tool_versions": {"python": "3.12", "node": "22", "pnpm": "9", "uv": "0.5", "psql": "16"},
        "steps": [
            {
                "step_id": "install_py",
                "command": "uv sync --frozen",
                "started_at": "2026-03-01T10:00:00Z",
                "finished_at": TS,
                "exit_code": 0,
                "output_tail": ["ok"],
            }
        ],
    }


def _hosted_run() -> dict[str, Any]:
    identity = {"issuer": "https://issuer.example", "subject": "user-1"}
    return {
        "schema_version": 1,
        "app_id": "status_desk",
        "frontend_url": "https://web.example.test",
        "api_url": "https://api.example.test",
        "run_at": TS,
        "deployed_sha": SHA,
        "deployed_sha_source": "operator_asserted",
        "checks": [{"id": "health", "result": "passed", "http_status": 200, "latency_ms": 120.5}],
        "cold_start_ms": 900,
        "warmup_requests": 3,
        "p95_ms": 310,
        "other_app_hosts_contacted": 0,
        "requests_sent": 54,
        "request_log_sha256": DIGEST,
        "mission": {
            "mission_id": "m-1",
            "state": "succeeded",
            "tool_invocations_succeeded": 2,
            "agent_run": {"provider_id": "provider-x", "outcome": "completed"},
            "verification_checks": [{"id": "digest", "result": "passed"}],
            "requester_identity_key": identity,
            "approver_identity_key": {"issuer": "https://issuer.example", "subject": "user-2"},
            "approval_ttl_seconds": 300,
        },
        "result": "passed",
        "storage_isolation_level": "provider_prefix_scoped",
    }


def _check_report() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "tool": "check_import_boundaries",
        "checks": [{"id": "B1", "result": "passed"}, {"id": "B2", "result": "skipped"}],
    }


def _reuse_proof() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "app_id": "status_desk",
        "baselines": [
            {"sha": SHA, "date": "2026-02-10", "reason": "Platform complete", "category": "initial"}
        ],
        "guard_runs": [
            {"run_at": TS, "head_sha": SHA, "exit_code": 0, "changed_file_count": 143}
        ],
        "changed_file_count": 143,
    }


FACTORIES = {
    "evidence-entry": _evidence_entry,
    "conformance-report": _conformance,
    "transcript": _transcript,
    "hosted-run": _hosted_run,
    "check-report": _check_report,
    "reuse-proof": _reuse_proof,
}


def test_schema_factories_cover_every_schema() -> None:
    assert set(FACTORIES) == set(SCHEMA_NAMES)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_valid_document_passes(name: str) -> None:
    assert validate(FACTORIES[name](), name) == []


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_unknown_top_level_field_rejected(name: str) -> None:
    doc = FACTORIES[name]()
    doc["surprise"] = 1
    findings = validate(doc, name)
    assert findings and "surprise" in findings[0]
    assert exit_for(findings) == Exit.FAILED


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_missing_required_field_rejected(name: str) -> None:
    doc = FACTORIES[name]()
    del doc["schema_version"]
    assert any("schema_version" in f for f in validate(doc, name))


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_non_object_rejected(name: str) -> None:
    assert validate([], name)


def test_schema_evidence_entry_rejects_bad_acceptance_ids() -> None:
    for bad in ("Z-016", "Z-000", "DOD-12", "DOD-00", "z-001", "Z-1", "Z-001 "):
        doc = _evidence_entry()
        doc["id"] = bad
        assert validate(doc, "evidence-entry"), bad
    for good in ("Z-001", "Z-015", "DOD-01", "DOD-11"):
        doc = _evidence_entry()
        doc["id"] = good
        assert validate(doc, "evidence-entry") == [], good


def test_schema_evidence_entry_nested_unknown_field_and_bad_values() -> None:
    doc = _evidence_entry()
    doc["runs"][0]["artifact"]["extra"] = True
    assert any("extra" in f for f in validate(doc, "evidence-entry"))

    doc = _evidence_entry()
    doc["runs"][0]["artifact"]["companions"][0]["role"] = "other"
    assert validate(doc, "evidence-entry")

    doc = _evidence_entry()
    doc["runs"][0]["tested_commit_sha"] = SHA.upper()
    assert validate(doc, "evidence-entry")

    doc = _evidence_entry()
    doc["storage_isolation_level"] = "bogus"
    assert validate(doc, "evidence-entry")

    doc = _evidence_entry()
    doc["runs"][0]["artifact"].pop("companions")
    assert validate(doc, "evidence-entry")


def test_schema_evidence_entry_optional_fields_may_be_absent() -> None:
    doc = _evidence_entry()
    del doc["storage_isolation_level"]
    doc["runs"][0]["artifact"]["companions"] = []
    assert validate(doc, "evidence-entry") == []


def test_schema_evidence_entry_cross_field_rules() -> None:
    doc = _evidence_entry()
    doc["runs"][0]["tests_executed"] = 13
    assert any("tests_executed" in f for f in validate(doc, "evidence-entry"))

    doc = _evidence_entry()
    doc["test_ids"] = ["b", "a"]
    assert any("sorted" in f for f in validate(doc, "evidence-entry"))

    doc = _evidence_entry()
    doc["test_ids"] = []
    assert any("automated_test" in f for f in validate(doc, "evidence-entry"))


def test_schema_conformance_rows_must_be_consistent() -> None:
    doc = _conformance()
    doc["rows"][0]["cases_total"] = 12
    assert any("cases_total" in f for f in validate(doc, "conformance-report"))

    doc = _conformance()
    doc["rows"][0]["skip_reasons"] = []
    assert any("skip_reasons" in f for f in validate(doc, "conformance-report"))

    doc = _conformance()
    doc["rows"][0].update(cases_total=10, cases_skipped=0)
    assert any("skip_reasons" in f for f in validate(doc, "conformance-report"))

    doc = _conformance()
    doc["rows"][0]["extra"] = 1
    assert validate(doc, "conformance-report")


def test_schema_transcript_invalid_cases() -> None:
    doc = _transcript()
    doc["platform"] = "darwin"
    assert validate(doc, "transcript")

    doc = _transcript()
    doc["steps"][0]["output_tail"] = ["x"] * 201
    assert validate(doc, "transcript")

    doc = _transcript()
    del doc["tool_versions"]["psql"]
    assert validate(doc, "transcript")

    doc = _transcript()
    doc["steps"][0]["exit_code"] = "0"
    assert validate(doc, "transcript")


def test_schema_hosted_run_invalid_cases() -> None:
    doc = _hosted_run()
    doc["deployed_sha_source"] = "measured"
    assert validate(doc, "hosted-run")

    doc = _hosted_run()
    doc["other_app_hosts_contacted"] = 1
    assert validate(doc, "hosted-run")

    doc = _hosted_run()
    doc["mission"]["agent_run"]["token"] = "x"
    assert validate(doc, "hosted-run")

    doc = _hosted_run()
    del doc["mission"]["approver_identity_key"]["subject"]
    assert validate(doc, "hosted-run")

    doc = _hosted_run()
    doc["frontend_url"] = "not a url"
    assert validate(doc, "hosted-run")


def test_schema_check_report_invalid_cases() -> None:
    doc = _check_report()
    doc["checks"][0]["result"] = "unknown"
    assert validate(doc, "check-report")

    doc = _check_report()
    doc["checks"][0]["exit_code"] = 0
    assert validate(doc, "check-report")


def test_schema_reuse_proof_invalid_cases() -> None:
    doc = _reuse_proof()
    doc["baselines"][0]["category"] = "other"
    assert validate(doc, "reuse-proof")

    doc = _reuse_proof()
    doc["baselines"] = []
    assert validate(doc, "reuse-proof")

    doc = _reuse_proof()
    doc["guard_runs"][0]["exit_code"] = 3
    assert validate(doc, "reuse-proof")

    doc = _reuse_proof()
    doc["baselines"][0]["sha"] = "abc"
    assert validate(doc, "reuse-proof")


def test_schema_validate_does_not_mutate_input() -> None:
    doc = _evidence_entry()
    snapshot = copy.deepcopy(doc)
    validate(doc, "evidence-entry")
    assert doc == snapshot


def test_schema_unknown_name_is_malformed_exit_2() -> None:
    findings = validate({}, "nope")
    assert findings[0].startswith(MALFORMED_PREFIX)
    assert exit_for(findings) == Exit.USAGE


def test_schema_missing_or_broken_schema_file_is_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(schema_module, "SCHEMA_DIR", tmp_path)
    assert exit_for(validate({}, "check-report")) == Exit.USAGE

    (tmp_path / "check-report.schema.json").write_text("{", encoding="utf-8")
    assert exit_for(validate({}, "check-report")) == Exit.USAGE

    (tmp_path / "check-report.schema.json").write_text('{"type": 5}', encoding="utf-8")
    assert exit_for(validate({}, "check-report")) == Exit.USAGE


def test_schema_validate_file_round_trip_and_malformed(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    write_json(good, _reuse_proof())
    assert validate_file(good, "reuse-proof") == []

    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert exit_for(validate_file(bad, "reuse-proof")) == Exit.USAGE
    assert exit_for(validate_file(tmp_path / "missing.json", "reuse-proof")) == Exit.USAGE


def test_schema_exit_for_clean_is_ok() -> None:
    assert exit_for([]) == Exit.OK
