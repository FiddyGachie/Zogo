"""Validators of ``providers/full_names.py`` and their wiring into the Cloud routes and store."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from cloud_provider_stub import StubProvider  # type: ignore[import-not-found]
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppRegistry
from platform_core.registry.loader import AppLoadResult
from platform_core.tenant_resolution import Membership
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings
from zogo_cloud.manifest import get_app_definition
from zogo_cloud.providers.credential import CREDENTIAL_REF_PATTERN
from zogo_cloud.providers.full_names import (
    FullNameError,
    canonical_names_match,
    connection_key,
    resolve_provider_instance,
    validate_full_name,
    validate_gitlab_full_name,
    validate_ref,
)
from zogo_cloud.store import CloudStore

ROOT = Path(__file__).resolve().parents[2]
KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
TENANT = uuid4()
SEG100 = "a" * 100


@pytest.mark.parametrize("provider", ["github", "local_fixture"])
@pytest.mark.parametrize(
    "name",
    ["octo/repo", "Octo-Cat/my.repo_1", "a/b", "sample-org-beta/ledger-service", "o/" + SEG100],
)
def test_github_names_accepted(provider: str, name: str) -> None:
    assert validate_full_name(provider, name) == name


@pytest.mark.parametrize("provider", ["github", "local_fixture"])
@pytest.mark.parametrize(
    "name",
    [
        "../..",
        "./x",
        "owner/..",
        "owner/.",
        "owner/repo.git",
        "owner",
        "a/b/c",
        "-owner/repo",
        "own_er/repo",
        "a" * 40 + "/repo",
        "owner/" + "a" * 101,
        "owner/re%2Fpo",
        "owner%2Frepo",
        "owner\\repo",
        "owner/re po",
        "owner/repo\x00",
        "owner/repo\n",
        "owner/répo",
        "owner//repo",
        "/owner/repo",
        "owner/repo/",
        "",
    ],
)
def test_github_names_rejected(provider: str, name: str) -> None:
    with pytest.raises(FullNameError):
        validate_full_name(provider, name)


def test_earlier_pattern_accepted_dot_dot_and_the_amended_validators_reject_it() -> None:
    earlier = r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$"  # design.md cloud_repository CHECK
    import re

    assert re.match(earlier, "../..") is not None
    for provider in ("github", "gitlab", "local_fixture", "local_checkout"):
        with pytest.raises(FullNameError):
            validate_full_name(provider, "../..")


def _segments(count: int) -> str:
    return "/".join(f"g{i}" for i in range(count))


@pytest.mark.parametrize(
    "name",
    [
        "group/project",
        "group/sub.group/sub_group/p-1",
        "_g/_p",
        _segments(21),
        "/".join([*[SEG100] * 5, "x" * 7]),  # 6 segments, 512 characters
    ],
)
def test_gitlab_names_accepted(name: str) -> None:
    assert validate_gitlab_full_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "../..",
        "group",
        _segments(22),
        "g/" + "a" * 101,
        "/".join([*[SEG100] * 5, "x" * 8]),  # 513 characters in total
        "group/project.git",
        "group/project.atom",
        "group./project",
        "group/project.",
        ".group/project",
        "-group/project",
        "group/pro%2Fject",
        "group%2Fproject",
        "group\\project",
        "group/pro ject",
        "group/pro\x00ject",
        "group//project",
        "group/./project",
        "group/../project",
        "group/projéct",
        "",
    ],
)
def test_gitlab_names_rejected(name: str) -> None:
    with pytest.raises(FullNameError):
        validate_gitlab_full_name(name)


def test_gitlab_segment_limits_are_exact() -> None:
    assert len(validate_gitlab_full_name("/".join([SEG100] * 5))) == 504
    with pytest.raises(FullNameError):
        validate_gitlab_full_name("g/" + "a" * 101)
    assert len(validate_gitlab_full_name("g/" + "a" * 100)) == 102


@pytest.mark.parametrize("name", ["local/repo", "local/My.Repo-1", "local/" + SEG100])
def test_local_checkout_names_accepted(name: str) -> None:
    assert validate_full_name("local_checkout", name) == name


@pytest.mark.parametrize(
    "name",
    [
        "other/repo",
        "Local/repo",
        "local",
        "local/a/b",
        "local/..",
        "local/.",
        "local/repo.git",
        "local/re po",
        "local/repo%2F",
        "local\\repo",
        "local/" + "a" * 101,
        "/local/repo",
    ],
)
def test_local_checkout_names_rejected(name: str) -> None:
    with pytest.raises(FullNameError):
        validate_full_name("local_checkout", name)


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(FullNameError):
        validate_full_name("bitbucket", "a/b")


@pytest.mark.parametrize(
    "ref", ["main", "release/1.2", "v1.0.0", "feature_x-y", "a" * 200, "a.b/c-d_e", "HEAD"]
)
def test_ref_accepted(ref: str) -> None:
    assert validate_ref(ref) == ref


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "a" * 201,
        "/main",
        "-main",
        "a..b",
        "a//b",
        "a@{1}",
        "main/",
        "main.lock",
        "a/b.lock",
        "ma in",
        "ma\\in",
        "ma%2Fin",
        "ma\x00in",
        "main\n",
        "ré",
        "a~1",
        "a^",
        "a:b",
    ],
)
def test_ref_rejected(ref: str) -> None:
    with pytest.raises(FullNameError):
        validate_ref(ref)


def test_provider_instance_rules() -> None:
    labels = ["corp", "team-2"]
    assert resolve_provider_instance("gitlab", None, labels) == "gitlab-com"
    assert resolve_provider_instance("gitlab", "gitlab-com", []) == "gitlab-com"
    assert resolve_provider_instance("gitlab", "corp", labels) == "corp"
    assert resolve_provider_instance("github", None, labels) is None
    assert resolve_provider_instance("local_fixture", None, labels) is None
    assert resolve_provider_instance("local_checkout", None, labels) is None
    for provider in ("github", "local_fixture", "local_checkout"):
        with pytest.raises(FullNameError):
            resolve_provider_instance(provider, "corp", labels)
        with pytest.raises(FullNameError):
            resolve_provider_instance(provider, "gitlab-com", labels)
    for bad in ("unknown", "Corp", "1corp", "", "corp ", "co/rp", "a" * 33, "corp\n"):
        with pytest.raises(FullNameError):
            resolve_provider_instance("gitlab", bad, labels)


def test_canonical_comparison_and_connection_key() -> None:
    assert canonical_names_match("Octo/Repo", "octo/repo")
    assert not canonical_names_match("octo/repo", "octo/renamed")
    assert connection_key("gitlab", "corp", "Group/Proj") == ("gitlab", "corp", "group/proj")
    assert connection_key("github", None, "O/R") == ("github", "", "o/r")
    assert connection_key("gitlab", "corp", "g/p") != connection_key("gitlab", "gitlab-com", "g/p")


def test_credential_ref_pattern_rejects_the_old_sample_value() -> None:
    assert CREDENTIAL_REF_PATTERN.fullmatch("sample-local-fixture") is None
    assert CREDENTIAL_REF_PATTERN.fullmatch("SAMPLE_LOCAL_FIXTURE") is not None


def test_shipped_sample_dataset_credential_refs_match_the_pattern() -> None:
    data = json.loads((ROOT / "config/sample-data/cloud/dataset.json").read_text("utf-8"))
    refs = {row["credential_ref"] for row in data["repositories"]}
    assert refs == {"SAMPLE_LOCAL_FIXTURE"}
    for row in data["repositories"]:
        validate_full_name(row["provider_id"], row["full_name"])


# ---- store


def _body(**updates: object) -> dict[str, object]:
    base: dict[str, object] = {
        "provider_id": "local_fixture",
        "full_name": "sample-org/payments-api",
        "credential_ref": "SAMPLE_LOCAL_FIXTURE",
    }
    base.update(updates)
    return {k: v for k, v in base.items() if v is not ...}


def test_store_defaults_gitlab_instance_and_keys_connections_by_instance_and_case() -> None:
    store = CloudStore()
    gitlab = _body(provider_id="gitlab", full_name="Grp/Sub/Proj", credential_ref="GL_TOKEN")
    row = store.add_repository(TENANT, gitlab, correlation_id="c")
    assert row.provider_instance == "gitlab-com"
    with pytest.raises(ValueError, match="repository_already_connected"):
        store.add_repository(TENANT, {**gitlab, "full_name": "grp/sub/proj"}, correlation_id="c")
    github = store.add_repository(
        TENANT,
        _body(provider_id="github", full_name="Grp/Proj", credential_ref="GH_TOKEN"),
        correlation_id="c",
    )
    assert github.provider_instance is None


def test_store_rejects_instance_outside_the_allowlist_and_for_other_providers() -> None:
    store = CloudStore()
    for data in (
        _body(provider_id="gitlab", full_name="g/p", provider_instance="corp"),
        _body(provider_instance="gitlab-com"),
        _body(full_name="../.."),
        _body(credential_ref="lower-case"),
        _body(credential_ref=None),
    ):
        with pytest.raises(ValueError, match="validation_error"):
            store.add_repository(TENANT, data, correlation_id="c")
    assert store.repositories(TENANT) == []


def test_store_local_checkout_records_not_applicable_credential_check() -> None:
    store = CloudStore()
    row = store.add_repository(
        TENANT,
        {"provider_id": "local_checkout", "full_name": "local/zogo"},
        correlation_id="c",
    )
    assert row.credential_ref is None
    assert row.credential_check["result"] == "not_applicable_local"
    assert row.credential_check["method"] == "none"
    assert row.credential_check["scopes"] == []
    for extra in ({"credential_ref": "SOME_TOKEN"}, {"read_only_attestation": True}):
        with pytest.raises(ValueError, match="validation_error"):
            store.add_repository(
                TENANT,
                {"provider_id": "local_checkout", "full_name": "local/other", **extra},
                correlation_id="c",
            )


# ---- routes


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        role = Role.VIEWER if subject == "viewer" else Role.OWNER
        return [Membership(TENANT, str(TENANT), role)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"]


def _client(monkeypatch: pytest.MonkeyPatch, env: str = "test") -> TestClient:
    monkeypatch.setenv("ZOGO_ENV", env)
    monkeypatch.setenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", KEY)
    monkeypatch.setenv("ZOGO_CLOUD_GITLAB_BASE_URLS", "corp=https://git.corp.example.com/gl")
    monkeypatch.setenv("ZOGO_CLOUD_CREDENTIAL_REFS", "GH_TOKEN,CORP_TOKEN=gitlab/corp")
    monkeypatch.delenv("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", raising=False)
    registry = AppRegistry()
    registry.register_definition(get_app_definition())
    settings = load_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
        }
    )
    app = create_app(
        settings,
        auth_adapter=_Auth(),
        directory=_Directory(),
        registry=registry,
        load_result=AppLoadResult(("cloud",), ()),
    )
    store = app.state.module_stores["cloud"]["cloud_routes"]
    # No live network: the factory reads through a stub transport.
    store.provider_factory = StubProvider(
        store.settings, credential_refs=("GH_TOKEN", "CORP_TOKEN")
    ).factory
    return TestClient(app)


def _post(client: TestClient, body: dict[str, object], who: str = "owner") -> object:
    return client.post(
        f"{API_PREFIX}/cloud/repositories",
        json=body,
        headers={"Authorization": f"Bearer {who}", "X-Zogo-App": "cloud"},
    )


def _code(response: object) -> str:
    return cast(str, response.json()["error"]["code"])  # type: ignore[attr-defined]


def test_route_accepts_the_shipped_sample_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _post(_client(monkeypatch), _body())
    assert response.status_code == 201, response.text  # type: ignore[attr-defined]
    assert response.json()["credential_ref"] == "SAMPLE_LOCAL_FIXTURE"  # type: ignore[attr-defined]


@pytest.mark.parametrize("field", ["base_url", "url", "host", "api_url", "endpoint"])
def test_route_rejects_endpoint_fields_with_422(
    monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    client = _client(monkeypatch)
    canary = "https://attacker.example.net/canary-path"
    response = _post(client, _body(**{field: canary}))
    assert response.status_code == 422  # type: ignore[attr-defined]
    assert _code(response) == "validation_error"
    assert canary not in response.text  # type: ignore[attr-defined]
    listed = client.get(
        f"{API_PREFIX}/cloud/repositories",
        headers={"Authorization": "Bearer owner", "X-Zogo-App": "cloud"},
    )
    assert listed.json() == []


@pytest.mark.parametrize(
    ("updates", "field"),
    [
        ({"full_name": "../.."}, "full_name"),
        ({"full_name": "owner/re%2Fpo"}, "full_name"),
        ({"full_name": "owner\\repo"}, "full_name"),
        ({"provider_id": "gitlab", "full_name": _segments(22)}, "full_name"),
        ({"provider_id": "gitlab", "provider_instance": "unlisted"}, "provider_instance"),
        ({"provider_instance": "gitlab-com"}, "provider_instance"),
        ({"credential_ref": "sample-local-fixture"}, "credential_ref"),
        (
            {"provider_id": "local_checkout", "full_name": "other/x", "credential_ref": ...},
            "full_name",
        ),
        ({"provider_id": "local_checkout", "full_name": "local/x"}, "credential_ref"),
        (
            {
                "provider_id": "local_checkout",
                "full_name": "local/x",
                "credential_ref": ...,
                "read_only_attestation": False,
            },
            "read_only_attestation",
        ),
    ],
)
def test_route_rejects_invalid_identifiers_with_field_path_only(
    monkeypatch: pytest.MonkeyPatch, updates: dict[str, object], field: str
) -> None:
    response = _post(_client(monkeypatch), _body(**updates))
    assert response.status_code == 422, response.text  # type: ignore[attr-defined]
    assert _code(response) == "validation_error"
    paths = [d["loc"][-1] for d in response.json()["error"]["details"]]  # type: ignore[attr-defined]
    assert field in paths
    assert "Invalid value" in response.text  # type: ignore[attr-defined]


def test_route_accepts_allowlisted_gitlab_instance_and_local_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(monkeypatch)
    gitlab = _post(
        client,
        _body(
            provider_id="gitlab",
            provider_instance="corp",
            full_name="grp/sub/proj",
            credential_ref="CORP_TOKEN",
        ),
    )
    assert gitlab.status_code == 201, gitlab.text  # type: ignore[attr-defined]
    assert gitlab.json()["provider_instance"] == "corp"  # type: ignore[attr-defined]
    duplicate = _post(
        client,
        _body(
            provider_id="gitlab",
            provider_instance="corp",
            full_name="GRP/sub/proj",
            credential_ref="CORP_TOKEN",
        ),
    )
    assert duplicate.status_code == 409  # type: ignore[attr-defined]
    assert _code(duplicate) == "repository_already_connected"
    local = _post(client, {"provider_id": "local_checkout", "full_name": "local/zogo"})
    assert local.status_code == 201, local.text  # type: ignore[attr-defined]
    assert local.json()["credential_check"]["result"] == "not_applicable_local"  # type: ignore[attr-defined]


def test_assessment_ref_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(monkeypatch)
    created = _post(client, _body())
    repository_id = created.json()["repository_id"]  # type: ignore[attr-defined]
    response = client.post(
        f"{API_PREFIX}/cloud/repositories/{repository_id}/assessments",
        json={"ref": "a..b"},
        headers={"Authorization": "Bearer owner", "X-Zogo-App": "cloud"},
    )
    assert response.status_code == 422
    assert _code(response) == "validation_error"


def _capabilities(client: TestClient, who: str = "viewer") -> dict[str, object]:
    response = client.get(
        f"{API_PREFIX}/cloud/capabilities",
        headers={"Authorization": f"Bearer {who}", "X-Zogo-App": "cloud"},
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, object], response.json())


def test_capabilities_in_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    body = _capabilities(_client(monkeypatch))
    providers = {p["provider_id"]: p for p in body["providers"]}  # type: ignore[attr-defined]
    assert set(providers) == {"github", "gitlab", "local_fixture", "local_checkout"}
    assert providers["gitlab"]["instances"] == [
        {"label": "gitlab-com", "host": "gitlab.com"},
        {"label": "corp", "host": "git.corp.example.com"},
    ]
    assert providers["local_fixture"]["enabled"] is True
    assert providers["local_checkout"] == {
        "provider_id": "local_checkout",
        "enabled": True,
        "reason": None,
    }
    assert body["remediation_types_by_provider"] == {
        "github": ["issue", "patch"],
        "gitlab": ["patch"],
        "local_fixture": ["patch"],
        "local_checkout": ["patch"],
    }
    assert body["scan_formats"] == ["sarif", "pip_audit", "npm_audit"]
    assert body["forecast_horizon_days_options"] == [7, 30, 90]
    text = json.dumps(body)
    for forbidden in ("GH_TOKEN", "CORP_TOKEN", "/gl", "https://"):
        assert forbidden not in text


def test_capabilities_disable_local_providers_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from zogo_cloud.capabilities import build_capabilities
    from zogo_cloud.settings import load_cloud_settings

    settings = load_cloud_settings(
        {"ZOGO_ENV": "production", "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY}
    )
    body = build_capabilities(settings, cwd=ROOT)
    providers = {p["provider_id"]: p for p in body["providers"]}  # type: ignore[attr-defined]
    assert providers["local_fixture"]["enabled"] is False
    assert providers["local_checkout"] == {
        "provider_id": "local_checkout",
        "enabled": False,
        "reason": "not_local_env",
    }
    assert providers["github"]["enabled"] is True


def test_capabilities_report_unavailable_checkout_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zogo_cloud import capabilities
    from zogo_cloud.settings import load_cloud_settings

    settings = load_cloud_settings({"ZOGO_ENV": "local", "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY})
    monkeypatch.setattr(capabilities, "_ancestor_has_git_entry", lambda cwd: False)
    isolated = capabilities.build_capabilities(settings, cwd=tmp_path)
    entry = {p["provider_id"]: p for p in isolated["providers"]}["local_checkout"]  # type: ignore[attr-defined]
    assert entry["enabled"] is False
    assert entry["reason"] == "checkout_root_unavailable"
    monkeypatch.setattr(capabilities, "_ancestor_has_git_entry", lambda cwd: True)
    found = capabilities.build_capabilities(settings, cwd=tmp_path)
    assert {p["provider_id"]: p for p in found["providers"]}["local_checkout"]["enabled"] is True  # type: ignore[attr-defined]
