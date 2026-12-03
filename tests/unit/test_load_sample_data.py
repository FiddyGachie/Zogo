"""Pure-logic tests for scripts/load_sample_data.py. No network, no database."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from scripts import dev
from scripts import load_sample_data as lsd

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "config" / "sample-data"

ROLES = {
    ("alice", "tenant_alpha"): "owner",
    ("bob", "tenant_alpha"): "member",
    ("carol", "tenant_beta"): "owner",
    ("dave", "tenant_alpha"): "member",
    ("dave", "tenant_beta"): "member",
}


def _cloud() -> dict[str, Any]:
    return json.loads((SAMPLE / "cloud" / "dataset.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _home() -> dict[str, Any]:
    return json.loads((SAMPLE / "home" / "dataset.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


# ---- gate


@pytest.mark.parametrize("value", ["local", "test"])
def test_gate_allows_local_and_test(value: str) -> None:
    assert lsd.gate({"ZOGO_ENV": value}) is None


@pytest.mark.parametrize(
    "env", [{}, {"ZOGO_ENV": ""}, {"ZOGO_ENV": "production"}, {"ZOGO_ENV": "staging"}]
)
def test_gate_refuses_everything_else(env: dict[str, str]) -> None:
    assert lsd.gate(env) is not None


# ---- idempotency keys and checksums


def test_idempotency_key_is_stable_and_distinct() -> None:
    a = lsd.idempotency_key("cloud", "assessment", "payments-api")
    assert a == lsd.idempotency_key("cloud", "assessment", "payments-api")
    assert a != lsd.idempotency_key("cloud", "assessment", "web-storefront")
    assert a != lsd.idempotency_key("home", "assessment", "payments-api")
    assert a.startswith(lsd.KEY_PREFIX)
    assert len(a) <= 64


def test_canonical_checksum_ignores_key_order() -> None:
    assert lsd.canonical_checksum({"b": 1, "a": [1, 2]}) == lsd.canonical_checksum(
        {"a": [1, 2], "b": 1}
    )
    assert lsd.canonical_checksum({"a": 1}) != lsd.canonical_checksum({"a": 2})


# ---- dataset validation


def test_shipped_cloud_dataset_is_valid() -> None:
    assert lsd.validate_cloud_dataset(_cloud(), ROLES, SAMPLE / "cloud") == []


def test_shipped_home_dataset_is_valid() -> None:
    assert lsd.validate_home_dataset(_home(), ROLES) == []


def test_shipped_status_desk_dataset_is_valid() -> None:
    data = json.loads((SAMPLE / "status-desk" / "dataset.json").read_text(encoding="utf-8"))
    assert lsd.validate_status_desk_dataset(data) == []


def test_cloud_covers_formats_severities_empty_and_malformed() -> None:
    data = _cloud()
    assert {e["format"] for e in data["scan_imports"]} == {"sarif", "pip_audit", "npm_audit"}
    assert any(e["expect"] == "rejected" for e in data["scan_imports"])
    text = " ".join(
        p.read_text(encoding="utf-8") for p in (SAMPLE / "cloud" / "scans").glob("*.json")
    )
    for severity in ("critical", "high", "medium", "moderate", "low"):
        assert severity in text
    counts = {}
    for entry in data["scan_imports"]:
        payload = json.loads((SAMPLE / "cloud" / entry["file"]).read_text(encoding="utf-8"))
        counts[entry["file"]] = payload
    assert any(p == {"dependencies": []} for p in counts.values())


def test_all_sample_files_have_no_real_advisory_ids() -> None:
    for path in SAMPLE.rglob("*"):
        if path.is_file():
            assert lsd.find_forbidden_identifiers(path.read_text(encoding="utf-8")) == [], path.name


@pytest.mark.parametrize(
    "text",
    ["CVE-2021-44228", "GHSA-abcd-1234-wxyz", "PYSEC-2024-12", "RUSTSEC-2020-0001"],
)
def test_forbidden_identifiers_are_detected(text: str) -> None:
    assert lsd.find_forbidden_identifiers(f"x {text} y")


def test_validation_rejects_real_id_in_scan(tmp_path: Path) -> None:
    data = _cloud()
    scans = tmp_path / "scans"
    scans.mkdir()
    for entry in data["scan_imports"]:
        (scans / Path(entry["file"]).name).write_text(
            (SAMPLE / "cloud" / entry["file"]).read_text(encoding="utf-8"), encoding="utf-8"
        )
    first = scans / "payments-api.pip-audit.json"
    first.write_text(
        first.read_text(encoding="utf-8").replace("ZOGO-SAMPLE-0001", "CVE-2020-12345"),
        encoding="utf-8",
    )
    errors = lsd.validate_cloud_dataset(data, ROLES, tmp_path)
    assert any("real-world advisory identifier" in e for e in errors)
    assert any("not ZOGO-SAMPLE" in e for e in errors)


def test_cloud_validation_rejects_member_connecting_repository() -> None:
    data = copy.deepcopy(_cloud())
    data["repositories"][0]["actor"] = "bob"
    errors = lsd.validate_cloud_dataset(data, ROLES, SAMPLE / "cloud")
    assert any("cannot connect repositories" in e for e in errors)


def test_cloud_validation_rejects_non_sample_repository_name() -> None:
    data = copy.deepcopy(_cloud())
    data["repositories"][0]["full_name"] = "acme/real-repo"
    errors = lsd.validate_cloud_dataset(data, ROLES, SAMPLE / "cloud")
    assert any("not sample-org/" in e for e in errors)


def test_cloud_validation_rejects_unknown_repository_in_scan() -> None:
    data = copy.deepcopy(_cloud())
    data["scan_imports"][0]["repository"] = "nope"
    assert any(
        "unknown repository" in e for e in lsd.validate_cloud_dataset(data, ROLES, SAMPLE / "cloud")
    )


def test_cloud_data_spans_both_tenants() -> None:
    tenants = {r["tenant"] for r in _cloud()["repositories"]}
    assert tenants == {"tenant_alpha", "tenant_beta"}


def test_home_validation_rejects_personal_data_and_real_looking_names() -> None:
    for bad in ("Sample jo@example.test", "Sample 555 123 4567", "Sample 12 Elm Street 5551234"):
        data = copy.deepcopy(_home())
        data["households"][0]["name"] = bad
        assert lsd.validate_home_dataset(data, ROLES), bad


def test_home_validation_requires_sample_prefix_and_simulated_flag() -> None:
    data = copy.deepcopy(_home())
    data["households"][0]["name"] = "Basement"
    assert any("must start with 'Sample '" in e for e in lsd.validate_home_dataset(data, ROLES))
    data = copy.deepcopy(_home())
    data["simulated"] = False
    assert any("simulated: true" in e for e in lsd.validate_home_dataset(data, ROLES))


def test_home_validation_detects_sensor_drift_from_scenario_file() -> None:
    data = copy.deepcopy(_home())
    data["households"][0]["sensors"].pop()
    assert any("sensors differ from scenario" in e for e in lsd.validate_home_dataset(data, ROLES))


def test_home_validation_rejects_unknown_scenario_and_member_creator() -> None:
    data = copy.deepcopy(_home())
    data["households"][0]["scenario_id"] = "does_not_exist_v1"
    data["households"][1]["actor"] = "bob"
    errors = lsd.validate_home_dataset(data, ROLES)
    assert any("scenario file missing" in e for e in errors)
    assert any("cannot create households" in e for e in errors)


def test_home_has_empty_state_view_and_alpha_data() -> None:
    data = _home()
    assert any(v["expect_households"] == [] for v in data["user_views"])
    assert any(h["tenant"] == "tenant_alpha" for h in data["households"])


def test_personal_data_problem_thresholds() -> None:
    assert lsd.personal_data_problem("Sample Kitchen 12") is None
    assert lsd.personal_data_problem("call 123456") is None  # six digits
    assert lsd.personal_data_problem("call 1234567") is not None
    assert lsd.personal_data_problem("a@b.co") is not None


def test_parse_only() -> None:
    assert lsd.parse_only("cloud,home") == ["cloud", "home"]
    with pytest.raises(ValueError):
        lsd.parse_only("cloud,bogus")


# ---- report writing


def test_write_reports_creates_json_and_markdown_without_secrets(tmp_path: Path) -> None:
    secret = "supersecretvalue123"  # noqa: S105
    report = dev.Report(secrets={"ZOGO_TOKEN": secret})
    report.passed("cloud:repository", "sample-org/payments-api", "created")
    report.skipped("home:household", "Sample X", f"already present {secret}")
    report.failed("cloud:scan-import", "file.json", "HTTP 500 boom")
    json_path, md_path = lsd.write_reports(report, tmp_path, {"only": ["cloud"]})
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["overall"] == "FAIL"
    assert data["counts"] == {"PASS": 1, "FAIL": 1, "SKIP": 1}
    assert data["flags"] == {"only": ["cloud"]}
    markdown = md_path.read_text(encoding="utf-8")
    assert "| PASS | cloud:repository | sample-org/payments-api | created |" in markdown
    assert "A SKIP is not a pass" in markdown
    assert secret not in json_path.read_text(encoding="utf-8")
    assert secret not in markdown
    assert json_path.name == "sample-data-report.json"
    assert md_path.name == "sample-data-report.md"


def test_derive_roles_maps_names() -> None:
    from platform_core.seed import constants as seed

    roles = lsd.derive_roles(seed.MEMBERSHIPS, seed.TENANTS)
    assert roles[("alice", "tenant_alpha")] == "owner"
    assert roles[("dave", "tenant_beta")] == "member"
    assert ("carol", "tenant_alpha") not in roles


# ---- api url and scenario length


@pytest.mark.parametrize("url", ["http://127.0.0.1:8001", "http://localhost:8011/"])
def test_parse_api_url_accepts_loopback(url: str) -> None:
    assert lsd.parse_api_url(url).startswith("http://")
    assert not lsd.parse_api_url(url).endswith("/")


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8001",
        "http://example.test:8001",
        "http://127.0.0.1",
        "http://127.0.0.1:8001/api/v1",
        "http://user@127.0.0.1:8001?x=1",
    ],
)
def test_parse_api_url_rejects_everything_else(url: str) -> None:
    with pytest.raises(ValueError):
        lsd.parse_api_url(url)


def test_home_validation_requires_advance_to_cover_the_scenario() -> None:
    data = copy.deepcopy(_home())
    house = next(h for h in data["households"] if h["scenario_id"] == "water_leak_basement_v1")
    house["advance_seconds"] = 10
    assert any("shorter than the scenario" in e for e in lsd.validate_home_dataset(data, ROLES))
    assert lsd.scenario_last_offset("water_leak_basement_v1") == 60
