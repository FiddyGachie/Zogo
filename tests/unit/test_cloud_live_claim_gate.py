"""Offline tests for the Live_Claim gate (cloud-security Requirements 29.8 and 29.10)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "validate_workspace.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("validate_workspace_live", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vw = _load()
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    providers = tmp_path / "apps/zogo-cloud/domain/zogo_cloud/providers"
    providers.mkdir(parents=True)
    (providers / "github.py").write_text("# github adapter\n", encoding="utf-8")
    (providers / "gitlab.py").write_text("# gitlab adapter\n", encoding="utf-8")
    (providers / "local_fixture.py").write_text("# ignored\n", encoding="utf-8")
    (tmp_path / "docs/evidence").mkdir(parents=True)
    (tmp_path / "apps/zogo-cloud/web/src").mkdir(parents=True)
    return tmp_path


def _evidence(root: Path, **overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "schema_version": 1,
        "provider_id": "github",
        "provider_instance": "github",
        "instance_kind": None,
        "host": "api.github.com",
        "repository": "a" * 64,
        "visibility": "private",
        "executed_at": "2026-12-01T00:00:00Z",
        "commit_sha": "b" * 40,
        "api_version": "2022-11-28",
        "provider_version": None,
        "credential_check": {
            "result": "read_only_verified",
            "method": "x_oauth_scopes",
            "scopes": [],
        },
        "transport": "network",
        "request_methods_seen": ["GET"],
        "request_count": 12,
        "checks": {"get_repository": {"status": "passed"}},
        "rate_limit_headers_seen": ["x-ratelimit-remaining"],
        "zogo_commit": "c" * 40,
        "adapter_sha256": vw.provider_adapter_sha256(root),
        "result": "passed",
    }
    data.update(overrides)
    return data


def _write(root: Path, name: str, data: object) -> None:
    (root / "docs/evidence" / name).write_text(json.dumps(data), encoding="utf-8")


def _claim(root: Path, text: str = "GitHub is verified against the live service.") -> None:
    (root / "README.md").write_text(text + "\n", encoding="utf-8")


def test_passing_evidence_accepts_claim(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws))
    _claim(ws)
    assert vw.check_live_claims(ws) == []


def test_claim_in_cloud_web_source_and_docs_is_checked(ws: Path) -> None:
    (ws / "apps/zogo-cloud/web/src/copy.ts").write_text(
        'const t = "GitLab is live-verified";\n', encoding="utf-8"
    )
    (ws / "docs/x.md").write_text("GitHub verified live\n", encoding="utf-8")
    errors = vw.check_live_claims(ws)
    assert len(errors) == 2
    assert any("copy.ts" in e and "missing" in e for e in errors)


def test_missing_file_fails(ws: Path) -> None:
    _claim(ws)
    errors = vw.check_live_claims(ws)
    assert len(errors) == 1
    assert "cloud-provider-live-github.json is missing" in errors[0]


def test_status_not_passed_fails(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws, result="failed"))
    _claim(ws)
    assert "not 'passed'" in vw.check_live_claims(ws)[0]


def test_stale_adapter_hash_fails(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws))
    _claim(ws)
    assert vw.check_live_claims(ws) == []
    (ws / "apps/zogo-cloud/domain/zogo_cloud/providers/github.py").write_text(
        "# changed\n", encoding="utf-8"
    )
    errors = vw.check_live_claims(ws)
    assert len(errors) == 1 and "stale" in errors[0]


def test_local_fixture_change_does_not_stale(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws))
    _claim(ws)
    (ws / "apps/zogo-cloud/domain/zogo_cloud/providers/local_fixture.py").write_text(
        "# other\n", encoding="utf-8"
    )
    assert vw.check_live_claims(ws) == []


def test_invalid_json_fails(ws: Path) -> None:
    (ws / "docs/evidence/cloud-provider-live-github.json").write_text("{not json", encoding="utf-8")
    _claim(ws)
    assert "not valid JSON" in vw.check_live_claims(ws)[0]


def test_schema_violation_fails(ws: Path) -> None:
    data = _evidence(ws)
    del data["host"]
    _write(ws, "cloud-provider-live-github.json", data)
    _claim(ws)
    assert "lacks required field host" in vw.check_live_claims(ws)[0]


def test_secret_bearing_evidence_fails_without_echo(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws, host=FAKE_TOKEN))
    _claim(ws)
    errors = vw.check_live_claims(ws)
    assert len(errors) == 1 and "credential-like" in errors[0]
    assert FAKE_TOKEN not in errors[0]


def test_authorization_text_fails(ws: Path) -> None:
    _write(
        ws, "cloud-provider-live-github.json", _evidence(ws, provider_version="Authorization: x")
    )
    _claim(ws)
    assert "credential-like" in vw.check_live_claims(ws)[0]


def test_wrong_provider_in_evidence_fails(ws: Path) -> None:
    _write(ws, "cloud-provider-live-github.json", _evidence(ws, provider_id="gitlab"))
    _claim(ws)
    assert "another provider" in vw.check_live_claims(ws)[0]


def test_gitlab_com_claim_rejects_self_managed_evidence(ws: Path) -> None:
    _write(
        ws,
        "cloud-provider-live-gitlab.json",
        _evidence(
            ws, provider_id="gitlab", provider_instance="gitlab-acme", instance_kind="self_managed"
        ),
    )
    _claim(ws, "GitLab is verified live.")
    assert "self_managed evidence" in vw.check_live_claims(ws)[0]


def test_self_managed_claim_needs_self_managed_evidence(ws: Path) -> None:
    _write(
        ws,
        "cloud-provider-live-gitlab.json",
        _evidence(ws, provider_id="gitlab", instance_kind="gitlab.com"),
    )
    _claim(ws, "GitLab self-managed is verified live.")
    assert len(vw.check_live_claims(ws)) == 1
    _write(
        ws,
        "cloud-provider-live-gitlab-acme.json",
        _evidence(
            ws, provider_id="gitlab", provider_instance="gitlab-acme", instance_kind="self_managed"
        ),
    )
    assert vw.check_live_claims(ws) == []


def test_instance_label_mismatch_fails(ws: Path) -> None:
    _write(
        ws,
        "cloud-provider-live-gitlab-acme.json",
        _evidence(
            ws, provider_id="gitlab", provider_instance="gitlab-other", instance_kind="self_managed"
        ),
    )
    _claim(ws, "GitLab acme is verified live.")
    assert "does not match the claimed instance" in vw.check_live_claims(ws)[0]


@pytest.mark.parametrize(
    "text",
    [
        "GitHub is stub/fixture-only and is not verified against the live service.",
        "GitHub has not been verified live.",
        "GitLab is not live-verified.",
        "GitHub and GitLab are never verified live.",
        "No second real provider has been verified live.",
    ],
)
def test_honest_negative_wording_passes(ws: Path, text: str) -> None:
    _claim(ws, text)
    assert vw.check_live_claims(ws) == []


def test_real_workspace_has_no_unevidenced_live_claim() -> None:
    assert vw.check_live_claims(SCRIPT.parents[1]) == []
