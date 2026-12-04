"""Smoke tests of the pure parts of ``scripts/cloud_self_assess.py`` (no network, no API).

The pnpm document below is synthetic: invented package names, versions and identifiers.
"""

from __future__ import annotations

import pytest

from scripts.cloud_self_assess_lib import core, tools

SYNTHETIC_ADVISORIES = {
    "advisories": {
        "1": {
            "id": 1,
            "module_name": "pkg-a",
            "severity": "low",
            "title": "Synthetic low",
            "url": "https://example.invalid/1",
            "vulnerable_versions": "<1.0.0",
        },
        "2": {
            "id": 2,
            "module_name": "pkg-a",
            "severity": "high",
            "title": "Synthetic high",
            "url": "https://example.invalid/2",
            "vulnerable_versions": "<2.0.0",
        },
        "3": {"id": 3, "module_name": "pkg-b", "severity": "low"},  # no title
    },
    "metadata": {"vulnerabilities": {}},
}


def test_gate_requires_local_or_test() -> None:
    assert core.gate({"ZOGO_ENV": "local"}) is None
    assert core.gate({"ZOGO_ENV": "test"}) is None
    for bad in ({}, {"ZOGO_ENV": "production"}, {"ZOGO_ENV": ""}):
        message = core.gate(bad)
        assert message is not None and "ZOGO_ENV" in message


@pytest.mark.parametrize("url", ["http://127.0.0.1:8001", "http://localhost:9/"])
def test_loopback_urls_accepted(url: str) -> None:
    assert core.parse_api_url(url).startswith("http://")


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8001",
        "http://example.com:8001",
        "http://127.0.0.1",
        "http://127.0.0.1:8001/api",
        "http://user@127.0.0.1:8001",
        "http://127.0.0.1.evil.test:8001",
    ],
)
def test_other_urls_rejected(url: str) -> None:
    with pytest.raises(ValueError):
        core.parse_api_url(url)


def test_convert_pnpm_audit_copies_only_input_values() -> None:
    result = core.convert_pnpm_audit(SYNTHETIC_ADVISORIES)
    assert result.output is not None
    vulns = result.output["vulnerabilities"]
    assert result.output["auditReportVersion"] == 2
    assert list(vulns) == ["pkg-a"]
    assert vulns["pkg-a"]["severity"] == "high"
    assert vulns["pkg-a"]["range"] == "<1.0.0||<2.0.0"
    assert [v["source"] for v in vulns["pkg-a"]["via"]] == [1, 2]
    assert result.dropped_fields == core.DROPPED_FIELDS
    assert len(result.gaps) == 1 and "advisory 3" in result.gaps[0]
    assert core.convert_pnpm_audit(SYNTHETIC_ADVISORIES) == result


def test_pnpm_shapes_are_classified() -> None:
    assert core.classify_pnpm_audit({"auditReportVersion": 2, "vulnerabilities": {}}) == "npm_v2"
    assert core.classify_pnpm_audit(SYNTHETIC_ADVISORIES) == "advisories"
    assert core.classify_pnpm_audit({"something": 1}) == "unrecognised"
    assert core.classify_pnpm_audit([]) == "unrecognised"


def test_unrecognised_pnpm_output_imports_nothing() -> None:
    def fake(argv: object, timeout: float) -> tools.RunResult:
        if list(argv)[1:] == ["--version"]:  # type: ignore[call-overload]
            return tools.RunResult(0, "10.33.0\n", "")
        return tools.RunResult(1, '{"unexpected": true}', "")

    out = tools.produce_pnpm_audit(fake)
    assert out.status == "format_unrecognised" and out.payload is None


def test_missing_tool_is_reported_without_text() -> None:
    out = tools.produce_pnpm_audit(lambda argv, timeout: tools.RunResult(127, "", "", missing=True))
    assert out.status == "tool_missing" and out.payload is None


def test_cross_check_reports_identifier_absent_from_files() -> None:
    docs = [
        {"dependencies": [{"vulns": [{"id": "X-1"}]}]},
        {"runs": [{"results": [{"ruleId": "S1"}]}]},
    ]
    assert core.cross_check(["X-1", "S1"], docs) == []
    assert core.cross_check(["X-1", "NOT-THERE"], docs) == ["NOT-THERE"]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ('{"p":"C:\\\\Users\\\\a"}', "drive_path"),
        ('{"p":"/Users/someone/x"}', "home_path"),
        ('{"t":"ghp_abcdefghijklmnopqrstuvwx"}', "github_token"),
    ],
)
def test_scrub_rejects_paths_and_tokens(text: str, rule: str) -> None:
    assert rule in core.scrub_problems(text)


def test_scrub_rejects_canary_credential_and_root() -> None:
    canary = "canary-credential-value-123"
    assert core.scrub_problems(f"x {canary} y", secret_values=[canary]) == ["credential_value"]
    assert core.scrub_problems("at /srv/checkout/zogo", root="/srv/checkout/zogo") == [
        "checkout_root"
    ]
    assert core.scrub_problems('{"zogo_commit":"' + "a" * 40 + '"}') == []
