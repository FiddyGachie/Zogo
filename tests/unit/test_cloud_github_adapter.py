"""GitHubAdapter on Provider_Http_Client (Requirements 25.1-25.5, 25.7, 2.5-2.8, 3.14).

No real network: a counting ``httpx.MockTransport`` is injected through the client's transport
factory. Nothing here is a live check; probe P6 (the API version header value) is still pending.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import random
from collections.abc import Callable, Coroutine, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from zogo_cloud.providers import github_issue_writer
from zogo_cloud.providers.base_urls import build_github_base_url
from zogo_cloud.providers.credential import (
    CredentialCheck,
    CredentialRejection,
    classify_github_scopes,
)
from zogo_cloud.providers.full_names import FullNameError
from zogo_cloud.providers.github import GitHubAdapter
from zogo_cloud.providers.http_client import (
    GITHUB_API_VERSION,
    ProviderEndpoint,
    ProviderError,
    ProviderHttpClient,
)
from zogo_cloud.providers.models import CredentialRejectedError
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_observability.redaction import Redactor

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
CANARY = "ghp_canary-token-0123456789abcdef"
REF = "GH_CANARY_TOKEN"
SHA_A = "a" * 40
SHA_B = "b" * 40
WALL = 1_700_000_000.0


def _settings() -> CloudSettings:
    return load_cloud_settings(
        {
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_ENV": "test",
            "ZOGO_CLOUD_CREDENTIAL_REFS": REF,
        }
    )


class Rig:
    def __init__(
        self,
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        attested: bool = False,
    ) -> None:
        self.settings = _settings()
        self.requests: list[httpx.Request] = []

        def counting(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        def factory(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
            return httpx.MockTransport(counting)

        async def no_sleep(seconds: float) -> None:
            return None

        client = ProviderHttpClient(
            self.settings,
            resolver=lambda host: ("93.184.216.34",),
            transport_factory=factory,
            redactor=Redactor(env={}),
            environ={REF: CANARY},
            sleeper=no_sleep,
            wall_clock=lambda: WALL,
            rng=random.Random(3),  # noqa: S311
        )
        endpoint = ProviderEndpoint("github", None, build_github_base_url(self.settings), REF)
        self.adapter = GitHubAdapter(client, endpoint, self.settings, attested=attested)

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run(coro)


def _json(body: object, /, **headers: str) -> httpx.Response:
    headers.setdefault("x-oauth-scopes", "")
    return httpx.Response(200, json=body, headers=headers)


def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False).hexdigest()  # noqa: S324


# --- endpoints, headers, typed models -----------------------------------------------------


def test_each_method_uses_its_endpoint_and_sends_the_version_header_from_one_constant() -> None:
    data = b"hello"
    paths: dict[str, object] = {
        "/repos/o/n": {
            "full_name": "o/n",
            "default_branch": "main",
            "private": True,
            "visibility": "private",
            "unknown": 1,
        },
        "/repos/o/n/commits/main": {"sha": SHA_A},
        f"/repos/o/n/git/trees/{SHA_A}": {
            "sha": SHA_A,
            "truncated": False,
            "tree": [
                {"path": "a.py", "mode": "100644", "type": "blob", "sha": SHA_B, "size": 3},
                {"path": "d", "mode": "040000", "type": "tree", "sha": SHA_B},
            ],
        },
        f"/repos/o/n/git/blobs/{_blob_id(data)}": {
            "sha": _blob_id(data),
            "encoding": "base64",
            "content": base64.b64encode(data).decode(),
        },
        "/repos/o/n/issues/7": {"number": 7, "state": "open", "title": "t", "html_url": "u"},
        "/rate_limit": {
            "resources": {"core": {"limit": 60, "remaining": 59, "reset": 1_700_000_100}}
        },
    }
    rig = Rig(lambda r: _json(paths[r.url.path]))
    a = rig.adapter

    repo = rig.run(a.get_repository("o/n"))
    assert (repo.full_name, repo.default_branch, repo.private, repo.visibility) == (
        "o/n",
        "main",
        True,
        "private",
    )
    assert rig.run(a.resolve_ref("o/n", "main")) == SHA_A
    tree = rig.run(a.list_tree("o/n", SHA_A))
    assert [(e.path, e.type, e.blob_sha, e.size) for e in tree.entries] == [
        ("a.py", "blob", SHA_B, 3),
        ("d", "tree", SHA_B, None),
    ]
    assert rig.run(a.read_blob("o/n", SHA_A, _blob_id(data))) == data
    issue = rig.run(a.get_issue("o/n", 7))
    assert issue is not None and (issue.number, issue.state, issue.url) == (7, "open", "u")
    limits = rig.run(a.get_rate_limit())
    assert (limits.limit, limits.remaining, limits.source) == (60, 59, "provider_endpoint")
    assert limits.reset_at is not None and limits.reset_at.startswith("2023-11-14")

    assert len(rig.requests) == 6
    for request in rig.requests:
        assert request.method == "GET"
        assert request.headers["x-github-api-version"] == GITHUB_API_VERSION
        assert request.headers["accept"] == "application/vnd.github+json"
        assert request.url.host == "api.github.com"
    tree_request = rig.requests[2]
    assert dict(tree_request.url.params) == {"recursive": "1"}


def test_issue_writer_uses_the_same_version_constant() -> None:
    assert getattr(github_issue_writer, "GITHUB_API_VERSION") is GITHUB_API_VERSION  # noqa: B009
    assert GITHUB_API_VERSION not in Path(github_issue_writer.__file__).read_text("utf-8").replace(
        "GITHUB_API_VERSION", ""
    )


def test_ref_with_slash_is_one_encoded_segment() -> None:
    rig = Rig(lambda r: _json({"sha": SHA_A}))
    rig.run(rig.adapter.resolve_ref("o/n", "feature/x"))
    assert rig.requests[0].url.raw_path == b"/repos/o/n/commits/feature%2Fx"


@pytest.mark.parametrize("full_name", ["o", "o/n/extra", "../n", "o/..", "o/n%2F..", ""])
def test_bad_full_name_is_rejected_before_any_request(full_name: str) -> None:
    rig = Rig(lambda r: _json({}))
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.get_repository(full_name))
    assert rig.requests == []


@pytest.mark.parametrize("ref", ["", "..", ".", "a..b", "-x", "a b", "x.lock"])
def test_bad_ref_is_rejected_before_any_request(ref: str) -> None:
    rig = Rig(lambda r: _json({"sha": SHA_A}))
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.resolve_ref("o/n", ref))
    assert rig.requests == []


# --- Commit_SHA ----------------------------------------------------------------------------


@pytest.mark.parametrize("sha", ["A" * 40, "a" * 39, "a" * 41, "g" * 40, "", "a" * 64, f" {SHA_A}"])
def test_commit_sha_must_be_40_lowercase_hex(sha: str) -> None:
    rig = Rig(lambda r: _json({"sha": sha}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.resolve_ref("o/n", "main"))
    assert raised.value.code == "assessment_commit_unresolved"


@pytest.mark.parametrize("status", [404, 409, 422])
def test_unresolvable_ref_statuses_map_to_assessment_commit_unresolved(status: int) -> None:
    rig = Rig(lambda r: httpx.Response(status, json={"message": "provider text"}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.resolve_ref("o/n", "main"))
    assert raised.value.code == "assessment_commit_unresolved"
    assert "provider text" not in str(raised.value)


@pytest.mark.parametrize("sha", ["A" * 40, "a" * 39, "../x", SHA_A + "/x"])
def test_tree_and_blob_calls_accept_only_a_valid_sha_and_send_nothing_otherwise(sha: str) -> None:
    rig = Rig(lambda r: _json({}))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.list_tree("o/n", sha))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.read_blob("o/n", SHA_A, sha))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.read_blob("o/n", sha, SHA_A))
    assert rig.requests == []


# --- tree ----------------------------------------------------------------------------------


def test_truncated_tree_is_reported_and_ensure_complete_raises_repository_too_large() -> None:
    body = {"sha": SHA_A, "truncated": True, "tree": []}
    rig = Rig(lambda r: _json(body))
    listing = rig.run(rig.adapter.list_tree("o/n", SHA_A))
    assert listing.truncated is True
    with pytest.raises(ProviderError) as raised:
        listing.ensure_complete()
    assert raised.value.code == "repository_too_large"


def test_complete_tree_passes_ensure_complete() -> None:
    rig = Rig(lambda r: _json({"sha": SHA_A, "truncated": False, "tree": []}))
    listing = rig.run(rig.adapter.list_tree("o/n", SHA_A))
    assert listing.ensure_complete() is listing


@pytest.mark.parametrize(
    "entry",
    [
        {"path": "a", "mode": "100644", "type": "blob", "sha": "ABC"},
        {"path": "a", "mode": "100644", "type": "symlink", "sha": SHA_A},
        {"path": "a", "mode": "x", "type": "blob", "sha": SHA_A},
        {"path": "", "mode": "100644", "type": "blob", "sha": SHA_A},
        {"mode": "100644", "type": "blob", "sha": SHA_A},
    ],
)
def test_malformed_tree_entry_is_unexpected_response(entry: dict[str, object]) -> None:
    rig = Rig(lambda r: _json({"truncated": False, "tree": [entry]}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.list_tree("o/n", SHA_A))
    assert (raised.value.code, raised.value.reason) == (
        "git_provider_unavailable",
        "unexpected_response",
    )


# --- blob ----------------------------------------------------------------------------------


def _blob_response(data: bytes, sha: str | None = None, encoding: str = "base64") -> httpx.Response:
    return _json(
        {
            "sha": sha or _blob_id(data),
            "encoding": encoding,
            "content": base64.b64encode(data).decode(),
        }
    )


def test_blob_with_a_different_identifier_is_unexpected_response() -> None:
    data = b"abc"
    rig = Rig(lambda r: _blob_response(b"other", sha=_blob_id(data)))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.read_blob("o/n", SHA_A, _blob_id(data)))
    assert raised.value.reason == "unexpected_response"


def test_blob_identifier_field_mismatch_is_unexpected_response() -> None:
    rig = Rig(lambda r: _blob_response(b"abc", sha=SHA_B))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.read_blob("o/n", SHA_A, _blob_id(b"abc")))
    assert raised.value.reason == "unexpected_response"


def test_non_base64_blob_encoding_is_unexpected_response() -> None:
    rig = Rig(lambda r: _blob_response(b"abc", encoding="utf-8"))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.read_blob("o/n", SHA_A, _blob_id(b"abc")))
    assert raised.value.reason == "unexpected_response"


def test_blob_above_the_byte_cap_is_a_skip_not_an_error() -> None:
    data = b"x" * 100
    rig = Rig(lambda r: _blob_response(data))
    assert rig.run(rig.adapter.read_blob("o/n", SHA_A, _blob_id(data), max_bytes=10)) is None
    assert rig.run(rig.adapter.read_blob("o/n", SHA_A, _blob_id(data), max_bytes=100)) == data


# --- issues --------------------------------------------------------------------------------


def _issue(number: int, body: str = "", pr: bool = False) -> dict[str, object]:
    item: dict[str, object] = {"number": number, "state": "open", "title": "t", "body": body}
    if pr:
        item["pull_request"] = {"url": "x"}
    return item


def test_marker_search_excludes_pull_requests_and_uses_documented_query() -> None:
    page = [_issue(1, "has MARK"), _issue(2, "has MARK", pr=True), _issue(3, "none"), _issue(4)]
    rig = Rig(lambda r: _json(page))
    result = rig.run(rig.adapter.find_issues_by_marker("o/n", "MARK"))
    assert [i.number for i in result.issues] == [1]
    assert result.window_exhausted is False
    assert dict(rig.requests[0].url.params) == {
        "state": "all",
        "sort": "created",
        "direction": "desc",
        "per_page": "100",
        "page": "1",
    }


def test_marker_search_reads_pages_by_number_and_stops_at_a_short_page() -> None:
    full = [_issue(n, "MARK" if n == 150 else "") for n in range(1, 101)]
    short = [_issue(150, "MARK")]

    def handler(request: httpx.Request) -> httpx.Response:
        return _json(full if request.url.params["page"] == "1" else short)

    rig = Rig(handler)
    result = rig.run(rig.adapter.find_issues_by_marker("o/n", "MARK"))
    assert [r.url.params["page"] for r in rig.requests] == ["1", "2"]
    assert [i.number for i in result.issues] == [150]
    assert result.window_exhausted is False


def test_pull_requests_count_toward_page_fullness() -> None:
    full_of_prs = [_issue(n, "MARK", pr=True) for n in range(1, 101)]
    rig = Rig(lambda r: _json(full_of_prs))
    result = rig.run(rig.adapter.find_issues_by_marker("o/n", "MARK"))
    assert result.issues == ()
    assert len(rig.requests) == rig.settings.git_marker_search_pages
    assert result.window_exhausted is True


def test_marker_search_never_follows_link_headers() -> None:
    full = [_issue(n) for n in range(1, 101)]
    rig = Rig(lambda r: _json(full, link='<https://evil.example/next>; rel="next"'))
    rig.run(rig.adapter.find_issues_by_marker("o/n", "MARK"))
    assert {r.url.host for r in rig.requests} == {"api.github.com"}


def test_empty_marker_is_rejected_without_a_request() -> None:
    rig = Rig(lambda r: _json([]))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.find_issues_by_marker("o/n", ""))
    assert rig.requests == []


def test_get_issue_reports_a_pull_request_as_not_an_issue() -> None:
    rig = Rig(lambda r: _json(_issue(9, pr=True)))
    assert rig.run(rig.adapter.get_issue("o/n", 9)) is None


@pytest.mark.parametrize("number", [0, -1, True])
def test_get_issue_rejects_non_positive_numbers(number: int) -> None:
    rig = Rig(lambda r: _json({}))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.get_issue("o/n", number))
    assert rig.requests == []


# --- X-OAuth-Scopes ------------------------------------------------------------------------


def test_classify_github_scopes_table() -> None:
    assert classify_github_scopes(True, [], False) == CredentialCheck(
        "read_only_verified", "x_oauth_scopes", ()
    )
    assert classify_github_scopes(True, ["read:org", "read:user"], False) == CredentialCheck(
        "read_only_verified", "x_oauth_scopes", ("read:org", "read:user")
    )
    assert classify_github_scopes(True, ["repo"], True) == CredentialRejection(
        "credential_write_scope_detected", ("repo",)
    )
    assert classify_github_scopes(True, ["read:org", "admin:org", "repo"], False) == (
        CredentialRejection("credential_write_scope_detected", ("admin:org", "repo"))
    )
    assert classify_github_scopes(False, [], True) == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    assert classify_github_scopes(False, [], False) == CredentialRejection(
        "credential_scope_unverifiable"
    )


@pytest.mark.parametrize("scopes", ["repo", "public_repo", "admin:org", "read:org, repo"])
def test_classic_write_scope_is_rejected_and_the_credential_is_not_sent_again(scopes: str) -> None:
    rig = Rig(
        lambda r: _json({"full_name": "o/n", "default_branch": "m"}, **{"x-oauth-scopes": scopes})
    )
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.code == "credential_write_scope_detected"
    assert set(raised.value.scopes) <= set(scopes.replace(" ", "").split(","))
    assert raised.value.scopes and all(not s.startswith("read:") for s in raised.value.scopes)
    assert rig.adapter.credential_blocked
    assert len(rig.requests) == 1
    for call in (
        rig.adapter.get_repository("o/n"),
        rig.adapter.resolve_ref("o/n", "main"),
        rig.adapter.get_rate_limit(),
    ):
        with pytest.raises(CredentialRejectedError) as again:
            rig.run(call)
        assert again.value.code == "credential_write_scope_detected"
    assert len(rig.requests) == 1


def test_write_scope_on_a_later_response_stops_every_further_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        scopes = "read:org" if calls["n"] == 1 else "read:org, repo"
        return _json({"full_name": "o/n", "default_branch": "m"}, **{"x-oauth-scopes": scopes})

    rig = Rig(handler)
    rig.run(rig.adapter.get_repository("o/n"))
    assert rig.adapter.credential_check == CredentialCheck(
        "read_only_verified", "x_oauth_scopes", ("read:org",)
    )
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.scopes == ("repo",)
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.get_repository("o/n"))
    assert len(rig.requests) == 2


def test_write_scope_on_a_later_marker_page_stops_paging() -> None:
    full = [_issue(n) for n in range(1, 101)]

    def handler(request: httpx.Request) -> httpx.Response:
        scopes = "" if request.url.params["page"] == "1" else "repo"
        return _json(full, **{"x-oauth-scopes": scopes})

    rig = Rig(handler)
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.find_issues_by_marker("o/n", "MARK"))
    assert len(rig.requests) == 2


def test_empty_scope_list_is_read_only_verified() -> None:
    rig = Rig(lambda r: _json({"full_name": "o/n", "default_branch": "m"}))
    rig.run(rig.adapter.get_repository("o/n"))
    assert rig.adapter.credential_check == CredentialCheck(
        "read_only_verified", "x_oauth_scopes", ()
    )
    assert not rig.adapter.credential_blocked


def _no_header(body: object) -> Callable[[httpx.Request], httpx.Response]:
    return lambda r: httpx.Response(200, json=body)


def test_fine_grained_token_without_attestation_is_unverifiable_and_not_blocked() -> None:
    rig = Rig(_no_header({"full_name": "o/n", "default_branch": "m"}), attested=False)
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.code == "credential_scope_unverifiable"
    assert raised.value.scopes == ()
    assert not rig.adapter.credential_blocked


def test_fine_grained_token_with_attestation_is_accepted() -> None:
    rig = Rig(_no_header({"full_name": "o/n", "default_branch": "m"}), attested=True)
    repo = rig.run(rig.adapter.get_repository("o/n"))
    assert repo.visibility == "public"
    assert rig.adapter.credential_check == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )


# --- rate limit and errors -----------------------------------------------------------------


def test_exhausted_rate_limit_with_a_far_reset_fails_without_another_request() -> None:
    reset = str(int(WALL) + 3600)
    rig = Rig(
        lambda r: _json(
            {"full_name": "o/n", "default_branch": "m"},
            **{"x-ratelimit-remaining": "0", "x-ratelimit-limit": "60", "x-ratelimit-reset": reset},
        )
    )
    rig.run(rig.adapter.get_repository("o/n"))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.code == "git_provider_rate_limited"
    assert len(rig.requests) == 1


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "provider_credential_rejected"),
        (403, "repository_not_accessible"),
        (404, "repository_not_accessible"),
        (302, "git_provider_unavailable"),
    ],
)
def test_statuses_map_to_codes_without_provider_text(status: int, code: str) -> None:
    rig = Rig(lambda r: httpx.Response(status, json={"message": "provider secret text"}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.code == code
    assert "provider secret text" not in str(raised.value)


def test_invalid_repository_body_is_unexpected_response() -> None:
    rig = Rig(lambda r: _json({"full_name": "o/n"}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    assert raised.value.reason == "unexpected_response"


# --- credential never in outputs -----------------------------------------------------------


def test_token_is_only_in_the_authorization_header() -> None:
    rig = Rig(
        lambda r: _json(
            {"full_name": "o/n", "default_branch": "main", "private": False},
            **{"x-oauth-scopes": "repo"},
        )
    )
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository("o/n"))
    request = rig.requests[0]
    assert request.headers["authorization"] == f"Bearer {CANARY}"
    assert CANARY not in str(request.url)
    for text in (str(raised.value), repr(raised.value), repr(rig.adapter.credential_blocked)):
        assert CANARY not in text
    assert CANARY not in repr(vars(raised.value))


def test_endpoint_must_be_github() -> None:
    settings = _settings()
    client = ProviderHttpClient(settings, environ={REF: CANARY})
    base = build_github_base_url(settings)
    other = ProviderEndpoint("gitlab", "gitlab-com", base, REF)
    with pytest.raises(ValueError):
        GitHubAdapter(client, other, settings)
