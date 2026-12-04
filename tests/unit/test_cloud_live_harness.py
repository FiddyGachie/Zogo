"""Offline tests for the Live_Tests harness helpers (cloud-security Requirement 29.1 to 29.7).

Fakes only: ``httpx.MockTransport`` stands in for the network and no request leaves the process.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from zogo_cloud.providers.models import RepositoryMetadata

from tests.integration.cloud_live.harness import (
    MAX_REQUESTS,
    REQUIRED_CHECKS,
    CheckResult,
    CountingTransport,
    EvidenceRefusedError,
    LiveHarnessViolation,
    RequestCounter,
    counting_transport_factory,
    evidence_file_name,
    load_config,
    missing_variables,
    overall_result,
    provider_adapter_sha256,
    scan_for_credential,
    skip_reason,
    write_evidence_atomic,
)
from tests.integration.cloud_live.live_checks import LiveRun, build_evidence

ROOT = Path(__file__).resolve().parents[2]
SECRET = "ghp_" + "Zx9Yw8Vv7Uu6Tt5Ss4Rr3Qq2Pp1Oo0"
GOOD_SHA = "a" * 40


def _gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "validate_workspace_harness", ROOT / "scripts" / "validate_workspace.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _passed_checks() -> dict[str, CheckResult]:
    return {name: CheckResult("passed", "ok") for name in REQUIRED_CHECKS}


def _document(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "schema_version": 1,
        "provider_id": "github",
        "transport": "network",
        "credential_check": {"result": "read_only_verified", "method": "x_oauth_scopes"},
        "checks": {"get_repository": {"status": "passed", "reason": "ok"}},
        "result": "passed",
    }
    base.update(overrides)
    return base


# -- variables -------------------------------------------------------------------------------


def test_missing_variables_names_only_never_values() -> None:
    environ = {"ZOGO_CLOUD_LIVE_TEST_GITHUB_CREDENTIAL_REF": "MY_GH_TOKEN", "MY_GH_TOKEN": ""}
    missing = missing_variables("github", environ)
    assert missing == ["ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO", "MY_GH_TOKEN"]
    reason = skip_reason("github", missing)
    assert "ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO" in reason and "MY_GH_TOKEN" in reason


def test_nothing_set_names_both_provider_variables() -> None:
    assert missing_variables("gitlab", {}) == [
        "ZOGO_CLOUD_LIVE_TEST_GITLAB_REPO",
        "ZOGO_CLOUD_LIVE_TEST_GITLAB_CREDENTIAL_REF",
    ]
    assert load_config("gitlab", {}) is None


def test_credential_ref_holding_a_secret_is_not_echoed() -> None:
    environ = {
        "ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO": "o/r",
        "ZOGO_CLOUD_LIVE_TEST_GITHUB_CREDENTIAL_REF": SECRET,
    }
    reason = skip_reason("github", missing_variables("github", environ))
    assert SECRET not in reason and "not a valid variable name" in reason


def test_config_loads_when_everything_is_set() -> None:
    environ = {
        "ZOGO_CLOUD_LIVE_TEST_GITLAB_REPO": "group/project",
        "ZOGO_CLOUD_LIVE_TEST_GITLAB_CREDENTIAL_REF": "MY_GL_TOKEN",
        "MY_GL_TOKEN": "x",
        "ZOGO_CLOUD_LIVE_TEST_ATTEST_READ_ONLY": "true",
    }
    config = load_config("gitlab", environ)
    assert config is not None
    assert config.instance_label == "gitlab-com" and config.attest_read_only is True


# -- request cap and methods -----------------------------------------------------------------


def test_counter_allows_sixty_and_refuses_the_sixty_first() -> None:
    counter = RequestCounter()
    for _ in range(MAX_REQUESTS):
        counter.admit("GET")
    with pytest.raises(LiveHarnessViolation):
        counter.admit("HEAD")
    assert counter.count == MAX_REQUESTS
    assert counter.violations == ["request_cap_reached"]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_counter_rejects_every_method_but_get_and_head(method: str) -> None:
    counter = RequestCounter()
    with pytest.raises(LiveHarnessViolation):
        counter.admit(method)
    assert counter.count == 0 and counter.violations == [f"method_rejected:{method}"]


def test_violation_is_not_a_type_the_http_client_swallows() -> None:
    assert not issubclass(LiveHarnessViolation, httpx.HTTPError | OSError | TimeoutError)


def _transport(calls: list[str], counter: RequestCounter) -> CountingTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(
            200, headers={"X-RateLimit-Remaining": "9", "Content-Type": "application/json"}
        )

    return CountingTransport(httpx.MockTransport(handler), counter)


def test_counting_transport_blocks_post_before_the_inner_transport() -> None:
    calls: list[str] = []
    counter = RequestCounter()

    async def go() -> None:
        async with httpx.AsyncClient(transport=_transport(calls, counter)) as client:
            await client.get("https://example.invalid/a")
            await client.head("https://example.invalid/a")
            with pytest.raises(LiveHarnessViolation):
                await client.post("https://example.invalid/a", content=b"x")

    asyncio.run(go())
    assert calls == ["GET", "HEAD"]
    assert counter.methods_seen == {"GET", "HEAD"}
    assert counter.rate_limit_headers == {"x-ratelimit-remaining"}


def test_counting_transport_stops_before_the_sixty_first_request() -> None:
    calls: list[str] = []
    counter = RequestCounter()

    async def go() -> None:
        async with httpx.AsyncClient(transport=_transport(calls, counter)) as client:
            for _ in range(MAX_REQUESTS):
                await client.get("https://example.invalid/a")
            with pytest.raises(LiveHarnessViolation):
                await client.get("https://example.invalid/a")

    asyncio.run(go())
    assert len(calls) == MAX_REQUESTS


def test_factory_wraps_each_new_transport_with_the_same_counter() -> None:
    counter = RequestCounter()
    built: list[object] = []

    def inner(host: str, addresses: object) -> httpx.AsyncBaseTransport:
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        built.append(transport)
        return transport

    factory = counting_transport_factory(counter, inner)
    first, second = factory("h", ["1.1.1.1"]), factory("h", ["1.1.1.1"])
    assert isinstance(first, CountingTransport) and isinstance(second, CountingTransport)
    assert len(built) == 2


# -- result rules ----------------------------------------------------------------------------


def test_overall_result_passed_only_when_required_checks_passed() -> None:
    counter = RequestCounter()
    assert overall_result(_passed_checks(), "read_only_verified", counter) == "passed"
    checks = _passed_checks()
    checks["read_blob"] = CheckResult("not_exercised", "none")
    assert overall_result(checks, "read_only_verified", counter) == "failed"
    checks = _passed_checks()
    checks["get_rate_limit"] = CheckResult("failed", "boom")
    assert overall_result(checks, "read_only_verified", counter) == "failed"


def test_write_scope_never_gives_passed_even_when_every_check_passed() -> None:
    assert (
        overall_result(_passed_checks(), "credential_write_scope_detected", RequestCounter())
        == "failed"
    )


def test_a_violation_never_gives_passed() -> None:
    counter = RequestCounter()
    with pytest.raises(LiveHarnessViolation):
        counter.admit("POST")
    assert overall_result(_passed_checks(), "read_only_verified", counter) == "failed"


# -- evidence writer -------------------------------------------------------------------------


def test_evidence_is_written_in_canonical_order_and_leaves_no_temp_file(tmp_path: Path) -> None:
    target = write_evidence_atomic(
        tmp_path, "cloud-provider-live-github.json", _document(), SECRET, executed=True
    )
    text = target.read_text(encoding="utf-8")
    assert (
        text
        == json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    )
    assert [p.name for p in tmp_path.iterdir()] == ["cloud-provider-live-github.json"]


def test_failed_replace_keeps_the_old_file_and_removes_the_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "cloud-provider-live-github.json"
    (tmp_path / name).write_text("old", encoding="utf-8")

    def boom(src: object, dst: object) -> None:
        raise OSError("disk")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk"):
        write_evidence_atomic(tmp_path, name, _document(), SECRET, executed=True)
    assert (tmp_path / name).read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == [name]


def test_credential_in_content_refuses_to_write(tmp_path: Path) -> None:
    document = _document(checks={"x": {"status": "failed", "reason": f"saw {SECRET}"}})
    with pytest.raises(EvidenceRefusedError) as raised:
        write_evidence_atomic(tmp_path, "e.json", document, SECRET, executed=True)
    assert SECRET not in str(raised.value)
    assert list(tmp_path.iterdir()) == []


def test_authorization_text_refuses_to_write(tmp_path: Path) -> None:
    document = _document(checks={"x": {"status": "failed", "reason": "Authorization: Bearer abc"}})
    with pytest.raises(EvidenceRefusedError):
        write_evidence_atomic(tmp_path, "e.json", document, SECRET, executed=True)
    assert list(tmp_path.iterdir()) == []
    assert scan_for_credential(b'{"a":"clean"}', SECRET) is False


def test_write_scope_with_passed_result_is_refused(tmp_path: Path) -> None:
    document = _document(
        credential_check={"result": "credential_write_scope_detected", "method": None}
    )
    with pytest.raises(EvidenceRefusedError):
        write_evidence_atomic(tmp_path, "e.json", document, SECRET, executed=True)
    assert list(tmp_path.iterdir()) == []


def test_skipped_or_non_network_run_never_creates_a_file(tmp_path: Path) -> None:
    with pytest.raises(EvidenceRefusedError):
        write_evidence_atomic(tmp_path, "e.json", _document(), SECRET, executed=False)
    with pytest.raises(EvidenceRefusedError):
        write_evidence_atomic(
            tmp_path, "e.json", _document(transport="fixture"), SECRET, executed=True
        )
    assert list(tmp_path.iterdir()) == []


def test_evidence_file_names() -> None:
    assert evidence_file_name("github", None) == "cloud-provider-live-github.json"
    assert evidence_file_name("gitlab", "gitlab-com") == "cloud-provider-live-gitlab.json"
    assert evidence_file_name("gitlab", "acme") == "cloud-provider-live-gitlab-acme.json"


# -- adapter hash and document shape ----------------------------------------------------------


def test_adapter_hash_skips_local_fixture_and_ignores_crlf(tmp_path: Path) -> None:
    providers = tmp_path / "apps/zogo-cloud/domain/zogo_cloud/providers"
    providers.mkdir(parents=True)
    (providers / "github.py").write_bytes(b"a\r\nb\r\n")
    (providers / "local_fixture.py").write_text("one", encoding="utf-8")
    first = provider_adapter_sha256(tmp_path)
    (providers / "local_fixture.py").write_text("two", encoding="utf-8")
    assert provider_adapter_sha256(tmp_path) == first
    (providers / "github.py").write_bytes(b"a\nb\n")
    assert provider_adapter_sha256(tmp_path) == first
    (providers / "github.py").write_bytes(b"changed\n")
    assert provider_adapter_sha256(tmp_path) != first


def test_adapter_hash_matches_the_claim_gate() -> None:
    assert provider_adapter_sha256(ROOT) == _gate().provider_adapter_sha256(ROOT)


def _run(visibility: str, name: str = "octo/repo") -> LiveRun:
    from tests.integration.cloud_live.harness import LiveConfig

    config = LiveConfig("github", name, "MY_GH_TOKEN", None, False)
    counter = RequestCounter()
    counter.admit("GET")
    run = LiveRun(config=config, counter=counter, host="api.github.com", executed=True)
    run.checks.update(_passed_checks())
    run.credential_result, run.credential_method = "read_only_verified", "x_oauth_scopes"
    run.metadata = RepositoryMetadata.model_validate(
        {
            "full_name": name,
            "default_branch": "main",
            "private": visibility != "public",
            "visibility": visibility,
        }
    )
    run.commit_sha = GOOD_SHA
    return run


def test_private_repository_name_is_hashed_and_public_one_is_kept() -> None:
    private = build_evidence(_run("private"), ROOT, "b" * 40)
    public = build_evidence(_run("public"), ROOT, "b" * 40)
    assert private["repository"] != "octo/repo" and len(str(private["repository"])) == 64
    assert public["repository"] == "octo/repo"
    assert public["provider_instance"] == "github" and public["instance_kind"] is None
    assert public["result"] == "passed" and public["transport"] == "network"
    assert public["adapter_sha256"] == provider_adapter_sha256(ROOT)


def test_evidence_without_a_repository_read_cannot_be_built() -> None:
    run = _run("public")
    run.metadata = None
    with pytest.raises(ValueError, match="no repository read"):
        build_evidence(run, ROOT, "b" * 40)


def test_built_evidence_validates_against_the_schema_and_is_writable(tmp_path: Path) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    document = build_evidence(_run("public"), ROOT, "b" * 40)
    schema = json.loads(
        (ROOT / "docs/evidence/schema/provider-live.schema.json").read_text("utf-8")
    )
    jsonschema.validate(document, schema)
    target = write_evidence_atomic(
        tmp_path, "cloud-provider-live-github.json", document, SECRET, executed=True
    )
    assert json.loads(target.read_text(encoding="utf-8"))["result"] == "passed"
