"""Tests for scripts/check_vuln_allowlist.py (platform-foundation Requirements 15.3, 15.4).

Uses fixture scanner output only. No scanner runs and no network is used.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_vuln_allowlist.py"
TODAY = date(2026, 6, 1)
HEADER = (
    "| Advisory ID | Package | Justification | Owner | Entry date | Expiry |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_vuln_allowlist", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


mod = _load()


def _pip(*vulns: tuple[str, str, list[str], str | None]) -> dict[str, object]:
    deps: list[dict[str, object]] = []
    for name, vid, aliases, severity in vulns:
        vuln: dict[str, object] = {"id": vid, "aliases": aliases, "fix_versions": ["9.9"]}
        if severity is not None:
            vuln["severity"] = severity
        deps.append({"name": name, "version": "1.0", "vulns": [vuln]})
    deps.append({"name": "clean", "version": "1.0", "vulns": []})
    return {"dependencies": deps, "fixes": []}


def _pnpm(severity: str, package: str = "lodash") -> dict[str, object]:
    return {
        "advisories": {
            "1100": {
                "id": 1100,
                "github_advisory_id": "GHSA-aaaa-bbbb-cccc",
                "module_name": package,
                "severity": severity,
                "cves": ["CVE-2026-0001"],
            }
        },
        "metadata": {},
    }


def _entries(row: str) -> list[object]:
    return list(mod.parse_allowlist(HEADER + row + "\n"))


def test_parse_allowlist_reads_rows_and_skips_header() -> None:
    entries = mod.parse_allowlist(
        "intro\n" + HEADER + "| GHSA-1 | pkg | why | me | 2026-05-01 | 2026-06-30 |\n"
    )
    assert len(entries) == 1
    assert entries[0].advisory_id == "GHSA-1"
    assert entries[0].expiry == date(2026, 6, 30)


def test_shipped_allowlist_parses_with_no_entries() -> None:
    text = mod.DEFAULT_ALLOWLIST.read_text(encoding="utf-8")
    assert mod.parse_allowlist(text) == []


@pytest.mark.parametrize(
    ("entered", "expiry", "active"),
    [
        ("2026-05-01", "2026-06-01", True),  # expires today
        ("2026-05-01", "2026-05-31", False),  # expired yesterday
        ("2026-05-30", "2026-08-28", True),  # exactly 90 days
        ("2026-05-30", "2026-08-29", False),  # 91 days
        ("2026-05-30", "2026-05-29", False),  # expiry before entry
        ("2026-05-30", "soon", False),
        ("30/05/2026", "2026-06-10", False),
        ("2026-02-30", "2026-06-10", False),  # impossible date
    ],
)
def test_entry_activity(entered: str, expiry: str, active: bool) -> None:
    entries = _entries(f"| GHSA-1 | pkg | why | me | {entered} | {expiry} |")
    assert bool(mod.active_entries(entries, TODAY)) is active


def test_entry_with_empty_field_is_absent() -> None:
    entries = _entries("| GHSA-1 | pkg |  | me | 2026-05-01 | 2026-06-30 |")
    assert mod.active_entries(entries, TODAY) == []


@given(days=st.integers(min_value=0, max_value=90))
def test_property_expiry_within_90_days_is_active(days: int) -> None:
    entered = date(2026, 1, 1)
    expiry = entered + timedelta(days=days)
    entries = _entries(
        f"| GHSA-1 | pkg | reviewed | owner | {entered.isoformat()} | {expiry.isoformat()} |"
    )

    assert len(mod.active_entries(entries, entered)) == 1


@given(days=st.integers(min_value=91, max_value=365))
def test_property_expiry_over_90_days_is_absent(days: int) -> None:
    entered = date(2026, 1, 1)
    expiry = entered + timedelta(days=days)
    entries = _entries(
        f"| GHSA-1 | pkg | reviewed | owner | {entered.isoformat()} | {expiry.isoformat()} |"
    )

    assert mod.active_entries(entries, entered) == []


def test_unallowlisted_high_pip_finding_blocks() -> None:
    findings = mod.parse_pip_audit(_pip(("Foo_Bar", "PYSEC-1", ["CVE-1"], "high")))
    assert len(mod.blocking_findings(findings, [], TODAY)) == 1


def test_pip_finding_without_severity_fails_closed() -> None:
    findings = mod.parse_pip_audit(_pip(("foo", "PYSEC-1", [], None)))
    assert findings[0].severity == "unknown"
    assert len(mod.blocking_findings(findings, [], TODAY)) == 1


def test_low_and_moderate_do_not_block() -> None:
    findings = mod.parse_pip_audit(_pip(("a", "X-1", [], "low"), ("b", "X-2", [], "moderate")))
    findings += mod.parse_pnpm_audit(_pnpm("moderate"))
    assert mod.blocking_findings(findings, [], TODAY) == []


def test_active_entry_matches_alias_and_normalized_package() -> None:
    findings = mod.parse_pip_audit(_pip(("Foo_Bar", "PYSEC-1", ["CVE-2026-9"], "critical")))
    entries = _entries("| cve-2026-9 | foo-bar | why | me | 2026-05-01 | 2026-06-30 |")
    assert mod.blocking_findings(findings, entries, TODAY) == []


def test_entry_for_other_package_does_not_release_finding() -> None:
    findings = mod.parse_pip_audit(_pip(("foo", "PYSEC-1", [], "high")))
    entries = _entries("| PYSEC-1 | other | why | me | 2026-05-01 | 2026-06-30 |")
    assert len(mod.blocking_findings(findings, entries, TODAY)) == 1


def test_expired_entry_leaves_finding_blocking() -> None:
    findings = mod.parse_pnpm_audit(_pnpm("high"))
    entries = _entries("| GHSA-aaaa-bbbb-cccc | lodash | why | me | 2026-01-01 | 2026-03-01 |")
    assert len(mod.blocking_findings(findings, entries, TODAY)) == 1


def test_pnpm_entry_matches_cve() -> None:
    findings = mod.parse_pnpm_audit(_pnpm("critical"))
    entries = _entries("| CVE-2026-0001 | lodash | why | me | 2026-05-01 | 2026-06-30 |")
    assert mod.blocking_findings(findings, entries, TODAY) == []


def test_malformed_reports_raise_input_error() -> None:
    with pytest.raises(mod.InputError):
        mod.parse_pip_audit({"nope": []})
    with pytest.raises(mod.InputError):
        mod.parse_pnpm_audit({"error": {"code": "ERR"}})
    with pytest.raises(mod.InputError):
        mod.parse_pnpm_audit([])


def _write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    allow = tmp_path / "allow.md"
    allow.write_text(
        HEADER + "| PYSEC-1 | foo | why | me | 2026-05-01 | 2026-06-30 |\n", encoding="utf-8"
    )
    pip = _write(tmp_path / "pip.json", _pip(("foo", "PYSEC-1", [], "high")))
    pnpm = _write(tmp_path / "pnpm.json", _pnpm("high"))
    base = ["--allowlist", str(allow), "--today", "2026-06-01"]

    assert mod.main([*base, "--pip-audit", str(pip)]) == 0
    assert mod.main([*base, "--pip-audit", str(pip), "--pnpm-audit", str(pnpm)]) == 1
    assert "blocking: javascript: lodash" in capsys.readouterr().err
    assert mod.main([*base, "--pip-audit", str(tmp_path / "missing.json")]) == 2
    expired = [*base[:2], "--today", "2026-07-01", "--pip-audit", str(pip)]
    assert mod.main(expired) == 1
    assert "expired" in capsys.readouterr().err


def test_missing_allowlist_file_means_empty(tmp_path: Path) -> None:
    pip = _write(tmp_path / "pip.json", _pip(("foo", "PYSEC-1", [], "high")))
    argv = ["--allowlist", str(tmp_path / "none.md"), "--pip-audit", str(pip)]
    assert mod.main(argv) == 1
