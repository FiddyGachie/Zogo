"""Provider factory, error-code table and the connect/assessment wiring (task 29.3).

No real network: every provider request goes through the counting stub transport of
``cloud_provider_stub``. Covers R24.9, R24.16, R27.6, R3.15, R30.12 and R20.13.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from cloud_provider_stub import (  # type: ignore[import-not-found]
    CANARY,
    StubProvider,
    default_handler,
)
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppRegistry
from platform_core.registry.loader import AppLoadResult
from platform_core.tenant_resolution import Membership
from zogo_api.errors import ERROR_STATUS
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings
from zogo_cloud.manifest import get_app_definition
from zogo_cloud.provider_errors import provider_error_to_api
from zogo_cloud.providers import local_checkout
from zogo_cloud.providers.factory import ProviderFactory
from zogo_cloud.providers.github import GitHubAdapter
from zogo_cloud.providers.gitlab import GitLabAdapter
from zogo_cloud.providers.http_client import ProviderError
from zogo_cloud.providers.local_checkout import LocalCheckoutAdapter
from zogo_cloud.providers.local_fixture import LocalFixtureAdapter
from zogo_cloud.providers.models import CredentialRejectedError
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_cloud.store import CloudStore

ROOT = Path(__file__).resolve().parents[2]
KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
TENANT_A, TENANT_B = uuid4(), uuid4()
GH_REF, CORP_REF, COM_REF = "GH_TOKEN", "CORP_TOKEN", "COM_TOKEN"
REFS = (GH_REF, CORP_REF, COM_REF)
CLOUD_CODES = (
    "provider_not_enabled",
    "credential_write_scope_detected",
    "provider_base_url_not_allowed",
    "git_provider_unavailable",
    "git_provider_rate_limited",
)


def _settings(extra: dict[str, str] | None = None) -> CloudSettings:
    env = {
        "ZOGO_ENV": "test",
        "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
        "ZOGO_CLOUD_GITLAB_BASE_URLS": "corp=https://git.corp.example.com/gl",
        "ZOGO_CLOUD_CREDENTIAL_REFS": (
            f"{GH_REF},{CORP_REF}=gitlab/corp,{COM_REF}=gitlab/gitlab-com"
        ),
    }
    env.update(extra or {})
    return load_cloud_settings(env)


def _strict(env: str) -> CloudSettings:
    return CloudSettings(env=env, secret_fingerprint_key=KEY)  # type: ignore[arg-type]


def _store_with(
    settings: CloudSettings, tenant: UUID, **body: Any
) -> tuple[CloudStore, UUID, StubProvider]:
    stub = StubProvider(settings, credential_refs=REFS, **body)
    store = CloudStore(settings=settings, provider_factory=stub.factory)
    return store, tenant, stub


def _connect_row(store: CloudStore, tenant: UUID, **updates: Any) -> UUID:
    data: dict[str, object] = {
        "provider_id": "github",
        "full_name": "octo/repo",
        "credential_ref": GH_REF,
    }
    data.update(updates)
    return store.add_repository(tenant, data, correlation_id="c").repository_id


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- resolution per provider and environment -----------------------------------------------


def test_endpoint_is_built_from_the_stored_label_and_settings_only() -> None:
    factory = ProviderFactory(_settings())
    github = factory.endpoint("github", None, GH_REF)
    assert (github.provider_id, github.provider_instance, github.credential_ref) == (
        "github",
        None,
        GH_REF,
    )
    assert github.base_url.host == "api.github.com"
    corp = factory.endpoint("gitlab", "corp", CORP_REF)
    assert corp.base_url.url == "https://git.corp.example.com/gl"
    com = factory.endpoint("gitlab", "gitlab-com", COM_REF)
    assert com.base_url.host == "gitlab.com"
    assert CANARY not in repr(corp)


def test_adapter_type_per_provider(tmp_path: Path) -> None:
    factory = ProviderFactory(_settings({"ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT": str(tmp_path)}))
    assert isinstance(factory.adapter("github", None, GH_REF), GitHubAdapter)
    assert isinstance(factory.adapter("gitlab", "corp", CORP_REF), GitLabAdapter)
    assert isinstance(factory.adapter("local_fixture", None, None), LocalFixtureAdapter)
    assert isinstance(factory.adapter("local_checkout", None, None), LocalCheckoutAdapter)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_local_providers_are_not_enabled_outside_local_and_test(env: str) -> None:
    factory = ProviderFactory(_strict(env))
    for provider in ("local_fixture", "local_checkout"):
        with pytest.raises(ProviderError) as raised:
            factory.adapter(provider, None, None)
        assert raised.value.code == "provider_not_enabled"
    # The remote providers stay available.
    assert isinstance(factory.adapter("github", None, GH_REF), GitHubAdapter)


def test_local_checkout_without_a_root_is_not_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_checkout, "_resolve_root", lambda settings: None)
    with pytest.raises(ProviderError) as raised:
        ProviderFactory(_settings()).adapter("local_checkout", None, None)
    assert raised.value.code == "provider_not_enabled"


@pytest.mark.parametrize("instance", ["ghost", None, "", "CORP"])
def test_gitlab_instance_outside_the_allowlist_is_not_enabled(instance: str | None) -> None:
    with pytest.raises(ProviderError) as raised:
        ProviderFactory(_settings()).adapter("gitlab", instance, CORP_REF)
    assert raised.value.code == "provider_not_enabled"


def test_a_remote_provider_without_a_credential_ref_is_refused() -> None:
    with pytest.raises(ProviderError) as raised:
        ProviderFactory(_settings()).adapter("github", None, None)
    assert raised.value.code == "credential_ref_unknown"


# --- tenant scoping: no provider request before the lookup ---------------------------------


def test_repository_of_another_tenant_or_app_is_not_found_with_zero_requests() -> None:
    store, tenant_a, stub = _store_with(_settings(), TENANT_A)
    repository_id = _connect_row(store, tenant_a)
    factory = stub.factory
    with pytest.raises(KeyError):
        factory.open_run(store, TENANT_B, "cloud", repository_id, correlation_id="c")
    with pytest.raises(KeyError):
        factory.open_run(store, tenant_a, "home", repository_id, correlation_id="c")
    with pytest.raises(KeyError):
        factory.open_run(store, tenant_a, "cloud", uuid4(), correlation_id="c")
    assert stub.count == 0
    assert factory.open_run(store, tenant_a, "cloud", repository_id, correlation_id="c")
    assert stub.count == 0  # building a run sends nothing


# --- one adapter per assessment run ---------------------------------------------------------


def test_each_run_has_its_own_adapter_and_a_blocked_credential_is_never_resent() -> None:
    settings = _settings()
    stub = StubProvider(
        settings, default_handler(github_scopes="repo, workflow"), credential_refs=REFS
    )
    store = CloudStore(settings=settings, provider_factory=stub.factory)
    repository_id = _connect_row(store, TENANT_A)
    run = stub.factory.open_run(store, TENANT_A, "cloud", repository_id, correlation_id="c")
    other = stub.factory.open_run(store, TENANT_A, "cloud", repository_id, correlation_id="c")
    assert run.adapter is not other.adapter
    with pytest.raises(CredentialRejectedError) as first:
        _run(run.adapter.get_repository("octo/repo"))
    assert first.value.code == "credential_write_scope_detected"
    assert stub.count == 1
    for _ in range(3):
        with pytest.raises(CredentialRejectedError):
            _run(run.adapter.get_repository("octo/repo"))
    assert stub.count == 1  # the blocked adapter sent nothing more


def test_gitlab_credential_is_inspected_at_the_start_of_every_run() -> None:
    settings = _settings()
    stub = StubProvider(settings, credential_refs=REFS)
    store = CloudStore(settings=settings, provider_factory=stub.factory)
    stored: dict[str, object] = {
        "result": "read_only_verified",
        "method": "gitlab_token_self",
        "scopes": ["read_api"],
    }
    repository_id = store.add_repository(
        TENANT_A,
        {
            "provider_id": "gitlab",
            "provider_instance": "corp",
            "full_name": "grp/proj",
            "credential_ref": CORP_REF,
        },
        correlation_id="c",
        credential_check=stored,
    ).repository_id
    for expected in (1, 2):
        run = stub.factory.open_run(store, TENANT_A, "cloud", repository_id, correlation_id="c1")
        _run(run.begin(store))
        assert stub.count == expected
        assert stub.requests[-1].url.raw_path.endswith(b"/personal_access_tokens/self")
    assert store.audit_events(TENANT_A) == []  # unchanged result: no event


def test_a_changed_gitlab_inspection_is_recorded_as_an_audit_event() -> None:
    settings = _settings()
    stub = StubProvider(
        settings, default_handler(gitlab_scopes=("read_repository",)), credential_refs=REFS
    )
    store = CloudStore(settings=settings, provider_factory=stub.factory)
    repository_id = store.add_repository(
        TENANT_A,
        {
            "provider_id": "gitlab",
            "provider_instance": "corp",
            "full_name": "grp/proj",
            "credential_ref": CORP_REF,
        },
        correlation_id="c",
        credential_check={
            "result": "read_only_verified",
            "method": "gitlab_token_self",
            "scopes": ["read_api"],
        },
    ).repository_id
    run = stub.factory.open_run(store, TENANT_A, "cloud", repository_id, correlation_id="corr-9")
    _run(run.begin(store))
    [event] = store.audit_events(TENANT_A)
    assert event["action"] == "credential_check_changed"
    assert event["new_scopes"] == ["read_repository"] and event["correlation_id"] == "corr-9"
    assert store.audit_events(TENANT_B) == []
    assert store.repository(TENANT_A, repository_id).credential_check["scopes"] == [
        "read_repository"
    ]
    assert CANARY not in repr(store.audit_events(TENANT_A))


def test_a_gitlab_write_scope_at_run_start_is_recorded_and_stops_the_run() -> None:
    settings = _settings()
    stub = StubProvider(
        settings, default_handler(gitlab_scopes=("read_api", "api")), credential_refs=REFS
    )
    store = CloudStore(settings=settings, provider_factory=stub.factory)
    repository_id = store.add_repository(
        TENANT_A,
        {
            "provider_id": "gitlab",
            "provider_instance": "corp",
            "full_name": "grp/proj",
            "credential_ref": CORP_REF,
        },
        correlation_id="c",
        credential_check={
            "result": "read_only_verified",
            "method": "gitlab_token_self",
            "scopes": ["read_api"],
        },
    ).repository_id
    run = stub.factory.open_run(store, TENANT_A, "cloud", repository_id, correlation_id="c")
    with pytest.raises(CredentialRejectedError):
        _run(run.begin(store))
    assert len(store.audit_events(TENANT_A)) == 1
    assert stub.count == 1


# --- error table ------------------------------------------------------------------------------


def test_error_table_statuses() -> None:
    assert {code: ERROR_STATUS[code] for code in CLOUD_CODES} == {
        "provider_not_enabled": 422,
        "credential_write_scope_detected": 422,
        "provider_base_url_not_allowed": 503,
        "git_provider_unavailable": 503,
        "git_provider_rate_limited": 503,
    }


def test_provider_error_mapping_uses_fixed_messages_and_retry_after_rule() -> None:
    for code in (
        "provider_not_enabled",
        "provider_base_url_not_allowed",
        "git_provider_unavailable",
    ):
        mapped = provider_error_to_api(ProviderError(code, "server_error", http_status=500))
        assert (mapped.code, mapped.status_code, mapped.headers) == (code, ERROR_STATUS[code], {})
        assert "server_error" not in mapped.message
    limited = provider_error_to_api(
        ProviderError("git_provider_rate_limited", retry_after_seconds=7)
    )
    assert limited.headers == {"Retry-After": "7"} and limited.status_code == 503
    for wait in (31, None):
        assert (
            provider_error_to_api(
                ProviderError("git_provider_rate_limited", retry_after_seconds=wait)
            ).headers
            == {}
        )
    unknown = provider_error_to_api(ProviderError("something_new"))
    assert unknown.code == "git_provider_unavailable"


def test_api_error_codes_are_documented() -> None:
    text = (ROOT / "docs" / "API-ERRORS.md").read_text(encoding="utf-8")
    for code in CLOUD_CODES:
        assert f"`{code}`" in text, code


# --- routes: connect flow, envelope shape --------------------------------------------------


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        tenant = TENANT_B if subject == "other" else TENANT_A
        return [Membership(tenant, str(tenant), Role.OWNER)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"]


def _api(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any = None,
    **stub_options: Any,
) -> tuple[TestClient, StubProvider, CloudStore]:
    monkeypatch.setenv("ZOGO_ENV", "test")
    monkeypatch.setenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", KEY)
    monkeypatch.setenv("ZOGO_CLOUD_GITLAB_BASE_URLS", "corp=https://git.corp.example.com/gl")
    monkeypatch.setenv(
        "ZOGO_CLOUD_CREDENTIAL_REFS", f"{GH_REF},{CORP_REF}=gitlab/corp,{COM_REF}=gitlab/gitlab-com"
    )
    monkeypatch.delenv("ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT", raising=False)
    registry = AppRegistry()
    registry.register_definition(get_app_definition())
    app = create_app(
        load_settings(
            {
                "ZOGO_ENV": "test",
                "ZOGO_AUTH_MODE": "local_test",
                "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
            }
        ),
        auth_adapter=_Auth(),
        directory=_Directory(),
        registry=registry,
        load_result=AppLoadResult(("cloud",), ()),
    )
    store = app.state.module_stores["cloud"]["cloud_routes"]
    stub = StubProvider(store.settings, handler, credential_refs=REFS, **stub_options)
    store.provider_factory = stub.factory
    return TestClient(app), stub, store


def _headers(who: str = "owner") -> dict[str, str]:
    return {"Authorization": f"Bearer {who}", "X-Zogo-App": "cloud"}


def _connect(client: TestClient, who: str = "owner", **updates: object) -> Any:
    body: dict[str, object] = {
        "provider_id": "github",
        "full_name": "octo/repo",
        "credential_ref": GH_REF,
    }
    body.update(updates)
    return client.post(f"{API_PREFIX}/cloud/repositories", json=body, headers=_headers(who))


def _assert_envelope(response: Any, code: str, status: int) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "correlation_id", "details"}
    assert body["error"]["code"] == code and body["error"]["correlation_id"]
    for leaked in ("provider text", CANARY, "api.github.com", "git.corp.example.com", "93.184"):
        assert leaked not in response.text


def test_connect_github_reads_through_the_adapter_and_stores_the_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub, store = _api(monkeypatch)
    response = _connect(client, read_only_attestation=True)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["default_branch"] == "trunk" and row["visibility"] == "private"
    assert row["credential_check"]["result"] == "read_only_verified"
    assert row["credential_check"]["method"] == "x_oauth_scopes"
    assert stub.count == 1 and stub.requests[0].url.path == "/repos/octo/repo"
    assert stub.requests[0].method == "GET"
    assert CANARY not in response.text and CANARY not in repr(store.audit_events(TENANT_A))


def test_connect_github_without_scope_header_records_the_attesting_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _stub, _store = _api(monkeypatch, default_handler(github_scopes=None))
    row = _connect(client, read_only_attestation=True).json()
    check = row["credential_check"]
    assert check["result"] == "scope_undetectable_attested"
    assert check["attested_by"] == {"issuer": "zogo-local", "subject": "owner"}
    denied = _connect(client, full_name="octo/other")
    assert denied.status_code == 422
    assert [d["loc"][-1] for d in denied.json()["error"]["details"]] == ["read_only_attestation"]


def test_connect_gitlab_inspects_the_token_before_reading_the_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub, _store = _api(monkeypatch)
    response = _connect(
        client,
        provider_id="gitlab",
        provider_instance="corp",
        full_name="grp/sub/proj",
        credential_ref=CORP_REF,
    )
    assert response.status_code == 201, response.text
    assert response.json()["credential_check"]["method"] == "gitlab_token_self"
    paths = [r.url.raw_path.decode() for r in stub.requests]
    assert paths[0].endswith("/personal_access_tokens/self") and "projects" in paths[1]


def test_write_scope_is_422_with_scope_names_and_nothing_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub, _store = _api(monkeypatch, default_handler(github_scopes="repo, read:org"))
    response = _connect(client, read_only_attestation=True)
    _assert_envelope(response, "credential_write_scope_detected", 422)
    assert response.json()["error"]["details"] == [{"scope": "repo"}]
    assert client.get(f"{API_PREFIX}/cloud/repositories", headers=_headers()).json() == []
    assert stub.count == 1


def test_rate_limit_and_unavailable_map_to_503_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limited, _s, _st = _api(
        monkeypatch,
        lambda r: httpx.Response(
            429, json={"message": "provider text"}, headers={"retry-after": "7"}
        ),
    )
    response = _connect(limited, read_only_attestation=True)
    _assert_envelope(response, "git_provider_rate_limited", 503)
    assert response.headers["Retry-After"] == "7"
    slow, _s2, _st2 = _api(
        monkeypatch,
        lambda r: httpx.Response(429, json={}, headers={"retry-after": "31"}),
    )
    long_wait = _connect(slow, read_only_attestation=True)
    _assert_envelope(long_wait, "git_provider_rate_limited", 503)
    assert "Retry-After" not in long_wait.headers
    down, _s3, _st3 = _api(
        monkeypatch, lambda r: httpx.Response(500, json={"message": "provider text"})
    )
    _assert_envelope(_connect(down, read_only_attestation=True), "git_provider_unavailable", 503)


def test_blocked_address_is_503_without_host_or_address(monkeypatch: pytest.MonkeyPatch) -> None:
    client, stub, _store = _api(monkeypatch, resolved_address="169.254.169.254")
    response = _connect(client, read_only_attestation=True)
    _assert_envelope(response, "provider_base_url_not_allowed", 503)
    assert "169.254" not in response.text
    assert stub.count == 0


def test_disabled_provider_is_422_provider_not_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub, _store = _api(monkeypatch)
    monkeypatch.setattr(local_checkout, "_resolve_root", lambda settings: None)
    body = {"provider_id": "local_checkout", "full_name": "local/x"}
    response = client.post(f"{API_PREFIX}/cloud/repositories", json=body, headers=_headers())
    _assert_envelope(response, "provider_not_enabled", 422)
    assert stub.count == 0
    assert client.get(f"{API_PREFIX}/cloud/repositories", headers=_headers()).json() == []


def test_other_tenant_repository_id_is_404_with_zero_provider_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub, _store = _api(monkeypatch)
    created = _connect(client, read_only_attestation=True).json()
    before = stub.count
    url = f"{API_PREFIX}/cloud/repositories/{created['repository_id']}/assessments"
    response = client.post(url, json={}, headers=_headers("other"))
    _assert_envelope(response, "not_found", 404)
    assert stub.count == before
    own = client.post(url, json={}, headers=_headers())
    assert own.status_code == 201, own.text
    assert stub.count == before  # a github run sends nothing until a read is made


def test_gitlab_assessment_start_inspects_the_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    client, stub, store = _api(monkeypatch)
    created = _connect(
        client,
        provider_id="gitlab",
        provider_instance="corp",
        full_name="grp/proj",
        credential_ref=CORP_REF,
    ).json()
    before = stub.count
    url = f"{API_PREFIX}/cloud/repositories/{created['repository_id']}/assessments"
    assert client.post(url, json={}, headers=_headers()).status_code == 201
    assert stub.count == before + 1
    assert stub.requests[-1].url.raw_path.endswith(b"/personal_access_tokens/self")
    assert store.audit_events(TENANT_A) == []
