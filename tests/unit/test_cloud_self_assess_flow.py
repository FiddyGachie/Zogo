"""Default-run tests of ``scripts/cloud_self_assess.py`` (task 32.2): fake runners, fake HTTP.

No network, no running API, no real tool. Fixtures under ``tests/fixtures/cloud/self_assessment/``
are synthetic (see ``docs/compatibility.md``): invented packages and ``ZOGO-SAMPLE-*`` ids.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped,unused-ignore]
import pytest

from scripts import cloud_self_assess as script
from scripts import dev
from scripts.cloud_self_assess_lib import core, flow, tools

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "cloud" / "self_assessment"
SCHEMA = ROOT / "docs" / "evidence" / "schema" / "cloud-self-assessment.schema.json"
COMMIT = "a" * 40
CANARY = "canary-credential-value-123"

Handler = Callable[[Sequence[str], float], tools.RunResult]


def load(name: str) -> dict[str, Any]:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


ADVISORIES = load("pnpm_advisories.synthetic.json")
V2 = load("npm_audit_v2.synthetic.json")
PIP_AUDIT_DOC = {"dependencies": [{"name": "sample-py", "version": "1.0", "vulns": []}]}
SARIF_DOC = {"version": "2.1.0", "runs": [{"results": []}]}


def ok(stdout: str = "", returncode: int = 0, stderr: str = "") -> tools.RunResult:
    return tools.RunResult(returncode, stdout, stderr)


def make_runner(
    *,
    pnpm: tools.RunResult | None = None,
    pip: tools.RunResult | None = None,
    ruff: tools.RunResult | None = None,
    versions: bool = True,
) -> Handler:
    """Fake command runner keyed on the argument list; never starts a process."""

    def runner(argv: Sequence[str], timeout: float) -> tools.RunResult:
        args = list(argv)
        if args[-1:] == ["--version"]:
            if not versions:
                return tools.RunResult(127, "", "", missing=True)
            return ok(f"{args[-2]} 9.9.9\n")
        if args[:2] == ["uv", "export"]:
            Path(args[args.index("-o") + 1]).write_text("sample-py==1.0\n", encoding="utf-8")
            return ok()
        if "pip-audit" in args:
            return pip or ok(json.dumps(PIP_AUDIT_DOC))
        if args[:2] == ["pnpm", "audit"]:
            return pnpm or ok(json.dumps(ADVISORIES), 1)
        if "ruff" in args:
            return ruff or ok(json.dumps(SARIF_DOC))
        if args[:2] == ["git", "rev-parse"]:
            return ok(COMMIT + "\n")
        if args[:2] == ["git", "status"]:
            return ok("")
        raise AssertionError(f"unexpected command {args}")

    return runner


# ------------------------------------------------------------------ gate and loopback


def test_gate_and_loopback_refusals_give_exit_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")

    def no_http(*_a: object, **_k: object) -> dev.Response:
        raise AssertionError("no request may be made before the gate passes")

    monkeypatch.setattr(dev, "http", no_http)
    monkeypatch.setenv("ZOGO_ENV", "production")
    assert script.main([]) == script.EXIT_PRECONDITION == 2
    monkeypatch.delenv("ZOGO_ENV")
    assert script.main([]) == 2
    monkeypatch.setenv("ZOGO_ENV", "test")
    assert script.main(["--api-url", "http://example.com:8001"]) == 2
    assert script.main(["--api-url", "https://127.0.0.1:8001"]) == 2


# ------------------------------------------------------------------ conversion fixtures


def test_advisories_fixture_conversion() -> None:
    assert core.classify_pnpm_audit(ADVISORIES) == "advisories"
    result = core.convert_pnpm_audit(ADVISORIES)
    assert result.output is not None
    vulns = result.output["vulnerabilities"]
    assert sorted(vulns) == ["sample-pkg-alpha", "sample-pkg-beta"]
    assert vulns["sample-pkg-alpha"]["severity"] == "critical"
    assert vulns["sample-pkg-alpha"]["range"] == "<1.0.0||<2.0.0"
    assert vulns["sample-pkg-beta"]["via"][0]["url"] == "https://example.invalid/ZOGO-SAMPLE-0003"
    assert len(result.gaps) == 1 and "advisory 9004" in result.gaps[0]
    # nothing invented: every string in the output occurs in the input (or is a fixed key)
    allowed = core.string_values(ADVISORIES) | {"sample-pkg-alpha", "sample-pkg-beta"}
    values = core.string_values(
        {k: v for k, v in result.output.items() if k != "auditReportVersion"}
    )
    names = {"name", "severity", "range", "via", "source", "dependency", "title", "url"}
    assert {v for v in values if v not in names} <= allowed | {"<1.0.0||<2.0.0"}


def test_v2_fixture_is_imported_unchanged() -> None:
    assert core.classify_pnpm_audit(V2) == "npm_v2"
    out = tools.produce_pnpm_audit(make_runner(pnpm=ok(json.dumps(V2), 1)))
    assert out.status == "imported" and out.reason == "ok"
    assert out.payload == V2 and not out.gaps and not out.dropped_fields


def test_advisories_fixture_through_producer_reports_gaps() -> None:
    out = tools.produce_pnpm_audit(make_runner())
    assert out.status == "imported" and out.reason == "converted_from_advisories"
    assert out.payload["auditReportVersion"] == 2
    assert out.dropped_fields == core.DROPPED_FIELDS and len(out.gaps) == 1
    assert any("installed version" in n for n in out.notes)


def test_format_unrecognised_for_other_shapes() -> None:
    for doc in ({"unexpected": True}, {"auditReportVersion": 3}, [1]):
        out = tools.produce_pnpm_audit(make_runner(pnpm=ok(json.dumps(doc), 1)))
        assert out.status == "format_unrecognised" and out.payload is None
    refused = core.convert_pnpm_audit(V2)
    assert refused.output is None


# ------------------------------------------------------------------ statuses, fake runners


def test_tool_missing() -> None:
    gone = make_runner(versions=False)
    for produce in (tools.produce_pnpm_audit, tools.produce_pip_audit, tools.produce_ruff):
        out = produce(gone)
        assert out.status == "tool_missing" and out.payload is None


def test_offline_unavailable() -> None:
    net = ok("", 1, "getaddrinfo ENOTFOUND registry.example.invalid")
    out = tools.produce_pnpm_audit(make_runner(pnpm=net))
    assert (out.status, out.reason) == ("offline_unavailable", "network_unreachable")
    out = tools.produce_pip_audit(make_runner(pip=ok("", 2, "Connection error: max retries")))
    assert out.status == "offline_unavailable" and out.payload is None


def test_tool_failed() -> None:
    out = tools.produce_pnpm_audit(make_runner(pnpm=ok("", 1, "boom")))
    assert (out.status, out.reason) == ("tool_failed", "unusable_output")
    timed = tools.RunResult(124, "", "", timed_out=True)
    out = tools.produce_pnpm_audit(make_runner(pnpm=timed))
    assert (out.status, out.reason) == ("tool_failed", "timeout")
    out = tools.produce_pip_audit(make_runner(pip=ok("not json", 0)))
    assert out.status == "tool_failed" and out.payload is None


def test_ruff_without_sarif_is_unsupported_and_pip_audit_exit_1_is_imported() -> None:
    assert tools.produce_ruff(make_runner(ruff=ok("text output"))).status == "tool_unsupported"
    out = tools.produce_pip_audit(make_runner(pip=ok(json.dumps(PIP_AUDIT_DOC), 1)))
    assert out.status == "imported" and out.payload == PIP_AUDIT_DOC


def test_reasons_never_hold_tool_text() -> None:
    secret_text = "C:\\Users\\someone\\tool failed ghp_abcdefghijklmnopqrstuvwx"  # noqa: S105
    out = tools.produce_pnpm_audit(make_runner(pnpm=ok(secret_text, 1, secret_text)))
    assert core.scrub_problems(json.dumps(out.to_dict())) == []


# ------------------------------------------------------------------ cross-check and scrub


def test_cross_check_identifier_absent_from_scan_files() -> None:
    converted = core.convert_pnpm_audit(ADVISORIES).output
    docs = [converted, PIP_AUDIT_DOC, SARIF_DOC]
    assert core.cross_check(["9002", "ZOGO-SAMPLE-ABSENT"], docs) == ["ZOGO-SAMPLE-ABSENT"]


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ("D:\\work\\zogo", "drive_path"),
        ("see /Users/someone/zogo", "home_path"),
        ("ghp_abcdefghijklmnopqrstuvwx", "github_token"),
    ],
)
def test_write_snapshot_refuses_unscrubbed_values(tmp_path: Path, value: str, rule: str) -> None:
    snap = _snapshot(limitations=[value])
    target = tmp_path / "snap.json"
    written, reason = flow.write_snapshot(
        snap, target, SCHEMA, root=str(ROOT), environ={}, force=False
    )
    assert not written and rule in reason and not target.exists()
    assert value not in reason


def test_write_snapshot_refuses_canary_credential(tmp_path: Path) -> None:
    environ = {"ZOGO_CLOUD_CREDENTIAL_REFS": "CANARY", "CANARY": CANARY}
    target = tmp_path / "snap.json"
    written, reason = flow.write_snapshot(
        _snapshot(limitations=[f"x {CANARY}"]),
        target,
        SCHEMA,
        root=str(ROOT),
        environ=environ,
        force=False,
    )
    assert not written and reason == "scrub_failed: credential_value" and not target.exists()


# ------------------------------------------------------------------ schema


def _snapshot(limitations: list[str] | None = None) -> dict[str, Any]:
    scans = [
        core.ScanOutcome("pip-audit", "pip_audit", "imported", "ok", "2.10.1", result_count=3),
        core.ScanOutcome("pnpm-audit", "npm_audit", "tool_missing", "not_installed"),
        core.ScanOutcome("ruff", "sarif", "skipped", "flag_skip_ruff"),
    ]
    assessment = flow.Assessment(
        finding_counts={"by_finding_type": {"code_weakness": 1}, "by_risk_band": {"low": 1}},
        limitations=limitations or [],
        cross_check_done=True,
    )
    return flow.build_snapshot("2025-01-02T03:04:05Z", COMMIT, False, scans, assessment)


def test_schema_accepts_scrubbed_snapshot_and_rejects_extras() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(_snapshot(), schema)
    assert "\\" not in SCHEMA.read_text(encoding="utf-8").replace("\\\\", "")
    for bad in ({"extra": 1}, {"schema_version": "2"}, {"zogo_commit": "abc"}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**_snapshot(), **bad}, schema)


def test_write_snapshot_no_longer_fails_with_schema_file_missing(tmp_path: Path) -> None:
    target = tmp_path / "snap.json"
    written, reason = flow.write_snapshot(
        _snapshot(), target, SCHEMA, root=str(ROOT), environ={}, force=False
    )
    assert (written, reason) == (True, "written")
    jsonschema.validate(
        json.loads(target.read_text(encoding="utf-8")), json.loads(SCHEMA.read_text("utf-8"))
    )
    again, why = flow.write_snapshot(_snapshot(), target, SCHEMA, root="", environ={}, force=False)
    assert not again and why == "target_exists_use_force"
    missing, why = flow.write_snapshot(
        _snapshot(), tmp_path / "x.json", tmp_path / "none.json", root="", environ={}, force=False
    )
    assert not missing and why == "schema_file_missing"


# ------------------------------------------------------------------ API flow, fake HTTP


class FakeApi:
    def __init__(
        self,
        *,
        health: int = 200,
        local_checkout_enabled: bool = True,
        findings: list[dict[str, Any]] | None = None,
        limitations: list[str] | None = None,
    ) -> None:
        self.health = health
        self.enabled = local_checkout_enabled
        self.findings = findings if findings is not None else []
        self.limitations = limitations or []
        self.calls: list[tuple[str, str, Mapping[str, str], object]] = []

    def __call__(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: object | None = None,
        timeout: float = 15.0,
    ) -> dev.Response:
        assert url.startswith("http://127.0.0.1:"), url
        path = url.split("/api/v1", 1)[1].split("?", 1)[0]
        self.calls.append((method, path, dict(headers or {}), body))

        def reply(status: int, data: object) -> dev.Response:
            return dev.Response(status, {}, json.dumps(data))

        if path == "/health":
            return reply(self.health, {})
        if path == "/cloud/capabilities":
            providers = [{"provider_id": "local_checkout", "enabled": self.enabled, "reason": "x"}]
            return reply(200, {"providers": providers})
        if (method, path) == ("POST", "/cloud/repositories"):
            return reply(201, {"repository_id": "repo-1"})
        if path.endswith("/scan-imports"):
            return reply(201, {"import_id": f"imp-{len(self.calls)}", "result_count": 2})
        if path.endswith("/assessments"):
            ids = [str(f["finding_id"]) for f in self.findings]
            return reply(201, {"assessment_id": "a1", "state": "succeeded", "finding_ids": ids})
        if path.endswith("/risk-report"):
            items = [{"finding_id": f["finding_id"], "risk_band": "low"} for f in self.findings]
            return reply(200, {"limitations": self.limitations, "items": items})
        if path == "/cloud/findings":
            return reply(200, self.findings)
        raise AssertionError(f"unexpected request {method} {path}")


def drive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    api: FakeApi,
    *extra: str,
    runner: Handler | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.setenv("ZOGO_ENV", "test")
    for name, value in (environ or {}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(dev, "http", api)
    monkeypatch.setattr(script, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(script, "EVIDENCE_DIR", tmp_path / "evidence")
    args: argparse.Namespace = script.build_parser().parse_args(list(extra))
    return script.run(args, runner or make_runner())


def finding(ident: str) -> dict[str, Any]:
    return {
        "finding_id": "f1",
        "finding_type": "vulnerable_dependency",
        "evidence": [{"excerpt": ident}],
    }


def test_api_down_and_capability_disabled_give_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert drive(monkeypatch, tmp_path, FakeApi(health=503)) == 2
    assert drive(monkeypatch, tmp_path, FakeApi(local_checkout_enabled=False)) == 2


def test_full_flow_passes_with_bearer_auth_and_converted_payload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    api = FakeApi(findings=[finding("9002")])
    code = drive(monkeypatch, tmp_path, api, "--write-snapshot")
    assert code == 0
    assert all(h.get("Authorization") == "Bearer test:alice" for _m, _p, h, _b in api.calls[2:])
    sent = [b for _m, p, _h, b in api.calls if p.endswith("/scan-imports")]
    assert len(sent) == 3 and any(
        isinstance(b, dict) and b.get("auditReportVersion") == 2 for b in sent
    )
    report = json.loads((tmp_path / "out" / "cloud-self-assessment-report.json").read_text("utf-8"))
    assert report["overall"] == "PASS" and report["wording"] == flow.WORDING
    assert report["cross_check"]["unknown_identifiers"] == []
    snaps = list((tmp_path / "evidence").glob("cloud-self-assessment-*.json"))
    assert len(snaps) == 1
    jsonschema.validate(
        json.loads(snaps[0].read_text("utf-8")), json.loads(SCHEMA.read_text("utf-8"))
    )
    assert core.scrub_problems(snaps[0].read_text("utf-8"), root=str(ROOT)) == []


def test_unknown_identifier_fails_with_exit_1_and_writes_no_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    api = FakeApi(findings=[finding("ZOGO-SAMPLE-ABSENT")])
    assert drive(monkeypatch, tmp_path, api, "--write-snapshot") == 1
    report = json.loads((tmp_path / "out" / "cloud-self-assessment-report.json").read_text("utf-8"))
    assert report["cross_check"]["unknown_identifiers"] == ["ZOGO-SAMPLE-ABSENT"]
    assert not list((tmp_path / "evidence").glob("*.json"))


def test_missing_tools_are_skips_not_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    api = FakeApi()
    code = drive(monkeypatch, tmp_path, api, runner=make_runner(versions=False))
    assert code == 0
    assert not any(p.endswith("/scan-imports") for _m, p, _h, _b in api.calls)
    report = json.loads((tmp_path / "out" / "cloud-self-assessment-report.json").read_text("utf-8"))
    assert {s["status"] for s in report["scans"]} == {"tool_missing"}
    assert "no_scan_imported" in report["assessment"]["limitations"]


def test_canary_credential_blocks_snapshot_with_exit_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    api = FakeApi(findings=[finding("9002")], limitations=[f"leak {CANARY}"])
    code = drive(
        monkeypatch,
        tmp_path,
        api,
        "--write-snapshot",
        environ={"ZOGO_CLOUD_CREDENTIAL_REFS": "ZOGO_TEST_CANARY", "ZOGO_TEST_CANARY": CANARY},
    )
    assert code == 1
    assert not list((tmp_path / "evidence").glob("*.json"))
