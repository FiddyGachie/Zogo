"""GitLabAdapter on Provider_Http_Client (Requirements 26.1-26.11, 2.7-2.9).

No real network: a counting ``httpx.MockTransport`` is injected through the client's transport
factory. Nothing here is a live check; probes P7 (encoded slash) and P9 (token self-inspection)
are still pending against a real instance.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import random
from collections.abc import Callable, Coroutine, Mapping, Sequence
from typing import Any

import httpx
import pytest
from zogo_cloud.providers.base_urls import build_gitlab_base_urls
from zogo_cloud.providers.credential import (
    CredentialCheck,
    CredentialRejection,
    classify_gitlab_scopes,
)
from zogo_cloud.providers.full_names import FullNameError
from zogo_cloud.providers.gitlab import CREDENTIAL_SCOPE_UNVERIFIED, GitLabAdapter
from zogo_cloud.providers.http_client import ProviderEndpoint, ProviderError, ProviderHttpClient
from zogo_cloud.providers.models import CredentialRejectedError
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_observability.redaction import Redactor

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
CANARY = "glpat-canary-token-0123456789abcdef"
REF = "GL_CANARY_TOKEN"
CORP_REF = "GL_CORP_TOKEN"
SHA_A = "a" * 40
SHA_B = "b" * 40
WALL = 1_700_000_000.0
PROJECT = b"/api/v4/projects/group%2Fsub%2Fproject"
NAME = "group/sub/project"
SELF = b"/api/v4/personal_access_tokens/self"


def _settings(extra: Mapping[str, str] | None = None) -> CloudSettings:
    env = {
        "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
        "ZOGO_ENV": "test",
        "ZOGO_CLOUD_CREDENTIAL_REFS": f"{REF}=gitlab/gitlab-com,{CORP_REF}=gitlab/corp",
        "ZOGO_CLOUD_GITLAB_BASE_URLS": "corp=https://git.example.com/gl",
    }
    env.update(extra or {})
    return load_cloud_settings(env)


def _token(*scopes: str, **extra: object) -> dict[str, object]:
    return {"scopes": list(scopes), "active": True, "revoked": False, "expires_at": None, **extra}


def _ok(body: object, /, **headers: str) -> httpx.Response:
    return httpx.Response(200, json=body, headers=headers)


class Rig:
    def __init__(
        self,
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        attested: bool = False,
        env: Mapping[str, str] | None = None,
        instance: str = "gitlab-com",
    ) -> None:
        self.settings = _settings(env)
        self.requests: list[httpx.Request] = []

        def counting(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        def factory(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
            return httpx.MockTransport(counting)

        async def no_sleep(seconds: float) -> None:
            return None

        self.client = ProviderHttpClient(
            self.settings,
            resolver=lambda host: ("93.184.216.34",),
            transport_factory=factory,
            redactor=Redactor(env={}),
            environ={REF: CANARY, CORP_REF: CANARY},
            sleeper=no_sleep,
            wall_clock=lambda: WALL,
            rng=random.Random(3),  # noqa: S311
        )
        ref = REF if instance == "gitlab-com" else CORP_REF
        base = build_gitlab_base_urls(self.settings)[instance]
        self.endpoint = ProviderEndpoint("gitlab", instance, base, ref)
        self.adapter = GitLabAdapter(self.client, self.endpoint, self.settings, attested=attested)

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run(coro)

    def paths(self) -> list[bytes]:
        return [r.url.raw_path.split(b"?")[0] for r in self.requests]


def _router(
    routes: Mapping[bytes, object], *, token: object | None = None, **headers: str
) -> Callable[[httpx.Request], httpx.Response]:
    """Answer the self-inspection with ``token`` and every other path from ``routes``."""
    token_body = _token("read_api") if token is None else token

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.split(b"?")[0]
        if path == SELF:
            return _ok(token_body, **headers)
        if path in routes:
            return _ok(routes[path], **headers)
        return httpx.Response(404, json={"message": "provider text"})

    return handler


def _project_body(**extra: object) -> dict[str, object]:
    return {
        "path_with_namespace": NAME,
        "default_branch": "main",
        "visibility": "private",
        "unknown": 1,
        **extra,
    }


def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False).hexdigest()  # noqa: S324


# --- endpoints, headers, typed models -----------------------------------------------------


def test_each_method_uses_its_endpoint_and_header_and_inspects_first() -> None:
    data = b"hello"
    routes: dict[bytes, object] = {
        PROJECT: _project_body(),
        PROJECT + b"/repository/commits/main": {"id": SHA_A},
        PROJECT + b"/repository/tree": [
            {"id": SHA_B, "name": "a.py", "type": "blob", "path": "a.py", "mode": "100644"},
            {"id": SHA_B, "name": "d", "type": "tree", "path": "d", "mode": "040000"},
        ],
        PROJECT + b"/repository/blobs/" + _blob_id(data).encode(): {
            "sha": _blob_id(data),
            "size": 5,
            "encoding": "base64",
            "content": base64.b64encode(data).decode(),
        },
        PROJECT + b"/issues/7": {"iid": 7, "state": "opened", "title": "t", "web_url": "u"},
    }
    rig = Rig(_router(routes))
    a = rig.adapter

    repo = rig.run(a.get_repository(NAME))
    assert (repo.full_name, repo.default_branch, repo.private, repo.visibility) == (
        NAME,
        "main",
        True,
        "private",
    )
    assert rig.run(a.resolve_ref(NAME, "main")) == SHA_A
    tree = rig.run(a.list_tree(NAME, SHA_A))
    assert [(e.path, e.type, e.blob_sha, e.size) for e in tree.entries] == [
        ("a.py", "blob", SHA_B, None),
        ("d", "tree", SHA_B, None),
    ]
    assert tree.truncated is False
    assert rig.run(a.read_blob(NAME, SHA_A, _blob_id(data))) == data
    issue = rig.run(a.get_issue(NAME, 7))
    assert issue is not None and (issue.number, issue.state, issue.url) == (7, "open", "u")

    assert rig.paths()[0] == SELF  # inspection before any repository request
    assert rig.paths().count(SELF) == 1  # and only once per adapter
    for request in rig.requests:
        assert request.method == "GET"
        assert request.headers["private-token"] == CANARY
        assert "authorization" not in request.headers
        assert request.url.host == "gitlab.com"
        assert b"merge_requests" not in request.url.raw_path
    assert dict(rig.requests[3].url.params) == {
        "ref": SHA_A,
        "recursive": "true",
        "per_page": "100",
        "page": "1",
    }


def test_self_managed_instance_uses_its_label_base_url_and_prefix() -> None:
    rig = Rig(
        lambda r: _ok(_token("read_api") if r.url.path.endswith("/self") else _project_body()),
        instance="corp",
    )
    rig.run(rig.adapter.get_repository(NAME))
    assert {r.url.host for r in rig.requests} == {"git.example.com"}
    assert rig.requests[0].url.raw_path == b"/gl/api/v4/personal_access_tokens/self"
    assert rig.requests[1].url.raw_path == b"/gl/api/v4/projects/group%2Fsub%2Fproject"


def test_ref_with_slash_is_one_encoded_segment() -> None:
    rig = Rig(_router({PROJECT + b"/repository/commits/feature%2Fx": {"id": SHA_A}}))
    assert rig.run(rig.adapter.resolve_ref(NAME, "feature/x")) == SHA_A
    assert rig.requests[1].url.raw_path == PROJECT + b"/repository/commits/feature%2Fx"


def test_endpoint_must_be_gitlab() -> None:
    settings = _settings()
    client = ProviderHttpClient(settings, environ={REF: CANARY})
    from zogo_cloud.providers.base_urls import build_github_base_url

    other = ProviderEndpoint("github", None, build_github_base_url(settings), REF)
    with pytest.raises(ValueError):
        GitLabAdapter(client, other, settings)


# --- nested paths and identifier validation -----------------------------------------------


def test_nested_path_of_21_segments_is_one_encoded_segment() -> None:
    name = "/".join(f"g{i}" for i in range(21))
    encoded = name.replace("/", "%2F").encode()
    rig = Rig(_router({b"/api/v4/projects/" + encoded: _project_body(path_with_namespace=name)}))
    assert rig.run(rig.adapter.get_repository(name)).full_name == name
    assert rig.requests[1].url.raw_path == b"/api/v4/projects/" + encoded


@pytest.mark.parametrize(
    "name",
    ["/".join(f"g{i}" for i in range(22)), "solo", "a/b%2Fc", "a//b", "a/../b", "a/b.git", ""],
)
def test_bad_full_name_is_rejected_before_any_request(name: str) -> None:
    rig = Rig(_router({}))
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.get_repository(name))
    assert rig.requests == []


@pytest.mark.parametrize("ref", ["", "..", "a..b", "-x", "a b", "x.lock"])
def test_bad_ref_is_rejected_before_any_request(ref: str) -> None:
    rig = Rig(_router({}))
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.resolve_ref(NAME, ref))
    assert rig.requests == []


@pytest.mark.parametrize("sha", ["A" * 40, "a" * 39, "../x", SHA_A + "/x"])
def test_tree_and_blob_calls_accept_only_a_valid_sha_and_send_nothing_otherwise(sha: str) -> None:
    rig = Rig(_router({}))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.list_tree(NAME, sha))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.read_blob(NAME, SHA_A, sha))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.read_blob(NAME, sha, SHA_A))
    assert rig.requests == []


# --- visibility, SHA, empty repository ----------------------------------------------------


@pytest.mark.parametrize(
    ("visibility", "expected", "private"),
    [
        ("public", "public", False),
        ("private", "private", True),
        ("internal", "internal", True),
        ("surprise", "internal", True),
        (None, "internal", True),
    ],
)
def test_visibility_mapping_keeps_internal_and_unknown_as_not_public(
    visibility: str | None, expected: str, private: bool
) -> None:
    rig = Rig(_router({PROJECT: _project_body(visibility=visibility)}))
    repo = rig.run(rig.adapter.get_repository(NAME))
    assert (repo.visibility, repo.private) == (expected, private)


@pytest.mark.parametrize("sha", ["A" * 40, "a" * 39, "a" * 41, "g" * 40, "", "a" * 64])
def test_commit_sha_must_be_40_lowercase_hex(sha: str) -> None:
    rig = Rig(_router({PROJECT + b"/repository/commits/main": {"id": sha}}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.resolve_ref(NAME, "main"))
    assert raised.value.code == "assessment_commit_unresolved"


@pytest.mark.parametrize("status", [400, 404, 409, 422])
def test_unresolvable_ref_statuses_map_to_assessment_commit_unresolved(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return httpx.Response(status, json={"message": "provider text"})

    rig = Rig(handler)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.resolve_ref(NAME, "main"))
    assert raised.value.code == "assessment_commit_unresolved"
    assert "provider text" not in str(raised.value)


def test_empty_repository_has_no_commit_to_assess() -> None:
    rig = Rig(_router({PROJECT: _project_body(default_branch=None)}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "assessment_commit_unresolved"


def test_invalid_project_body_is_unexpected_response() -> None:
    rig = Rig(_router({PROJECT: {"default_branch": "main"}}))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.reason == "unexpected_response"


# --- tree ---------------------------------------------------------------------------------


def _entries(count: int, kind: str = "blob", mode: str = "100644") -> list[dict[str, str]]:
    return [
        {"id": SHA_B, "name": f"f{n}", "type": kind, "path": f"f{n}", "mode": mode}
        for n in range(count)
    ]


def test_tree_follows_x_next_page_by_page_number_and_stops_when_absent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        if request.url.params["page"] == "1":
            link = '<https://evil/x>; rel="next"'
            return _ok(_entries(100), **{"x-next-page": "2", "link": link})
        return _ok(_entries(3), **{"x-next-page": ""})

    rig = Rig(handler)
    tree = rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert [r.url.params["page"] for r in rig.requests[1:]] == ["1", "2"]
    assert len(tree.entries) == 103 and tree.truncated is False
    assert {r.url.host for r in rig.requests} == {"gitlab.com"}


def test_tree_stops_at_full_page_without_x_next_page() -> None:
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok(_entries(100)))
    tree = rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert len(rig.requests) == 2 and len(tree.entries) == 100 and tree.truncated is False


def test_tree_reaching_the_page_cap_is_truncated_and_repository_too_large() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return _ok(_entries(100), **{"x-next-page": "9"})

    rig = Rig(handler, env={"ZOGO_CLOUD_GIT_MAX_PAGES": "3"})
    tree = rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert len(rig.requests) == 1 + 3
    assert tree.truncated is True
    with pytest.raises(ProviderError) as raised:
        tree.ensure_complete()
    assert raised.value.code == "repository_too_large"


def test_commit_and_symlink_entries_keep_type_and_mode_and_size_is_null() -> None:
    items = [
        {"id": SHA_B, "name": "sub", "type": "commit", "path": "sub", "mode": "160000"},
        {"id": SHA_B, "name": "ln", "type": "blob", "path": "ln", "mode": "120000"},
    ]
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok(items))
    tree = rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert [(e.type, e.mode, e.size) for e in tree.entries] == [
        ("commit", "160000", None),
        ("blob", "120000", None),
    ]


def test_empty_repository_tree_is_an_empty_complete_listing() -> None:
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok([]))
    tree = rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert tree.entries == () and tree.truncated is False


@pytest.mark.parametrize(
    "entry",
    [
        {"id": "ABC", "path": "a", "type": "blob", "mode": "100644"},
        {"id": SHA_A, "path": "a", "type": "symlink", "mode": "100644"},
        {"id": SHA_A, "path": "a", "type": "blob", "mode": "x"},
        {"id": SHA_A, "type": "blob", "mode": "100644"},
    ],
)
def test_malformed_tree_entry_is_unexpected_response(entry: dict[str, str]) -> None:
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok([entry]))
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.list_tree(NAME, SHA_A))
    assert (raised.value.code, raised.value.reason) == (
        "git_provider_unavailable",
        "unexpected_response",
    )


# --- blob ---------------------------------------------------------------------------------


def _blob_route(data: bytes, served: bytes, sha: str | None = None, enc: str = "base64") -> Rig:
    path = PROJECT + b"/repository/blobs/" + _blob_id(data).encode()
    body = {
        "sha": sha or _blob_id(served),
        "encoding": enc,
        "content": base64.b64encode(served).decode(),
    }
    return Rig(_router({path: body}))


def test_blob_with_a_different_identifier_is_unexpected_response() -> None:
    rig = _blob_route(b"abc", b"other")
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.read_blob(NAME, SHA_A, _blob_id(b"abc")))
    assert raised.value.reason == "unexpected_response"


def test_blob_identifier_field_mismatch_and_non_base64_are_unexpected_response() -> None:
    for rig in (_blob_route(b"abc", b"abc", sha=SHA_B), _blob_route(b"abc", b"abc", enc="text")):
        with pytest.raises(ProviderError) as raised:
            rig.run(rig.adapter.read_blob(NAME, SHA_A, _blob_id(b"abc")))
        assert raised.value.reason == "unexpected_response"


def test_blob_above_the_byte_cap_is_a_skip_not_an_error() -> None:
    data = b"x" * 100
    rig = _blob_route(data, data)
    assert rig.run(rig.adapter.read_blob(NAME, SHA_A, _blob_id(data), max_bytes=10)) is None
    assert rig.run(rig.adapter.read_blob(NAME, SHA_A, _blob_id(data), max_bytes=100)) == data


# --- issues -------------------------------------------------------------------------------


def _issue(iid: int, description: str = "", state: str = "opened") -> dict[str, object]:
    return {"iid": iid, "state": state, "title": "t", "description": description}


def test_marker_search_uses_documented_query_and_matches_descriptions() -> None:
    page = [_issue(1, "has MARK"), _issue(2, "none"), _issue(3, "MARK", "closed"), _issue(4)]
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok(page))
    result = rig.run(rig.adapter.find_issues_by_marker(NAME, "MARK"))
    assert [(i.number, i.state) for i in result.issues] == [(1, "open"), (3, "closed")]
    assert result.window_exhausted is False
    assert dict(rig.requests[1].url.params) == {
        "scope": "all",
        "state": "all",
        "order_by": "created_at",
        "sort": "desc",
        "per_page": "100",
        "page": "1",
    }
    assert rig.requests[1].url.raw_path.startswith(PROJECT + b"/issues?")


def test_marker_search_window_flag_is_set_when_the_page_window_ends() -> None:
    full = [_issue(n) for n in range(1, 101)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return _ok(full, **{"x-next-page": "9"})

    rig = Rig(handler)
    result = rig.run(rig.adapter.find_issues_by_marker(NAME, "MARK"))
    assert len(rig.requests) == 1 + rig.settings.git_marker_search_pages
    assert result.window_exhausted is True


def test_marker_search_stops_when_x_next_page_is_absent() -> None:
    full = [_issue(n) for n in range(1, 101)]
    rig = Rig(lambda r: _ok(_token("read_api")) if r.url.raw_path == SELF else _ok(full))
    result = rig.run(rig.adapter.find_issues_by_marker(NAME, "MARK"))
    assert len(rig.requests) == 2 and result.window_exhausted is False


def test_empty_marker_and_bad_issue_numbers_are_rejected_without_a_request() -> None:
    rig = Rig(_router({}))
    with pytest.raises(ValueError):
        rig.run(rig.adapter.find_issues_by_marker(NAME, ""))
    for number in (0, -1, True):
        with pytest.raises(ValueError):
            rig.run(rig.adapter.get_issue(NAME, number))
    assert rig.requests == []


# --- scopes -------------------------------------------------------------------------------


def test_classify_gitlab_scopes_table() -> None:
    assert classify_gitlab_scopes(True, ["read_api", "read_user"], False) == CredentialCheck(
        "read_only_verified", "gitlab_token_self", ("read_api", "read_user")
    )
    assert classify_gitlab_scopes(True, ["read_api", "api", "x"], True) == CredentialRejection(
        "credential_write_scope_detected", ("api", "x")
    )
    assert classify_gitlab_scopes(True, [], True) == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    assert classify_gitlab_scopes(False, [], False) == CredentialRejection(
        "credential_scope_unverifiable"
    )


@pytest.mark.parametrize(
    "scopes",
    [
        ("read_api",),
        ("read_repository",),
        ("read_user",),
        ("read_api", "read_repository", "read_user"),
    ],
)
def test_read_only_scopes_are_accepted(scopes: tuple[str, ...]) -> None:
    rig = Rig(_router({PROJECT: _project_body()}, token=_token(*scopes)))
    rig.run(rig.adapter.get_repository(NAME))
    assert rig.adapter.credential_check == CredentialCheck(
        "read_only_verified", "gitlab_token_self", scopes
    )
    assert rig.adapter.limitations == ()
    assert not rig.adapter.credential_blocked


@pytest.mark.parametrize(
    ("scopes", "offending"),
    [
        (("api",), ("api",)),
        (("read_api", "api"), ("api",)),
        (("read_repository", "write_repository"), ("write_repository",)),
        (("read_api", "sudo", "self_rotate"), ("sudo", "self_rotate")),
        (("read_api", "frobnicate"), ("frobnicate",)),
        (("READ_API",), ("READ_API",)),
    ],
)
def test_write_or_unknown_scope_is_rejected_before_any_project_request_and_blocks(
    scopes: tuple[str, ...], offending: tuple[str, ...]
) -> None:
    rig = Rig(_router({PROJECT: _project_body()}, token=_token(*scopes)), attested=True)
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "credential_write_scope_detected"
    assert raised.value.scopes == offending
    assert rig.paths() == [SELF]
    assert rig.adapter.credential_blocked and rig.adapter.credential_check is None
    for call in (
        rig.adapter.get_repository(NAME),
        rig.adapter.resolve_ref(NAME, "main"),
        rig.adapter.inspect_credential(),
    ):
        with pytest.raises(CredentialRejectedError) as again:
            rig.run(call)
        assert again.value.code == "credential_write_scope_detected"
    assert len(rig.requests) == 1


@pytest.mark.parametrize(
    "token",
    [
        _token("read_api", revoked=True),
        _token("read_api", active=False),
        _token("read_api", expires_at="2000-01-01"),
    ],
)
def test_revoked_inactive_or_expired_token_is_credential_rejected(token: dict[str, object]) -> None:
    rig = Rig(_router({PROJECT: _project_body()}, token=token), attested=True)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "provider_credential_rejected"
    assert rig.paths() == [SELF]


def test_token_expiring_in_the_future_is_accepted() -> None:
    rig = Rig(
        _router({PROJECT: _project_body()}, token=_token("read_api", expires_at="2999-12-31"))
    )
    rig.run(rig.adapter.get_repository(NAME))
    assert rig.adapter.credential_check is not None


def test_empty_scope_list_needs_the_attestation() -> None:
    rig = Rig(_router({PROJECT: _project_body()}, token=_token()))
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "credential_scope_unverifiable"
    assert rig.paths() == [SELF] and not rig.adapter.credential_blocked

    attested = Rig(_router({PROJECT: _project_body()}, token=_token()), attested=True)
    attested.run(attested.adapter.get_repository(NAME))
    assert attested.adapter.limitations == (CREDENTIAL_SCOPE_UNVERIFIED,)


def _inspection_down(status: int) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return httpx.Response(status, json={"message": "provider text"})
        return _ok(_project_body())

    return handler


@pytest.mark.parametrize("status", [404, 401, 403])
def test_inspection_unavailable_with_attestation_continues_with_the_limitation(status: int) -> None:
    rig = Rig(_inspection_down(status), attested=True)
    repo = rig.run(rig.adapter.get_repository(NAME))
    assert repo.full_name == NAME
    assert rig.paths() == [SELF, PROJECT]
    assert rig.adapter.credential_check == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    assert rig.adapter.limitations == (CREDENTIAL_SCOPE_UNVERIFIED,)


@pytest.mark.parametrize("status", [404, 401, 403])
def test_inspection_unavailable_without_attestation_is_unverifiable_and_sends_no_project_request(
    status: int,
) -> None:
    rig = Rig(_inspection_down(status), attested=False)
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "credential_scope_unverifiable"
    assert "provider text" not in str(raised.value)
    assert rig.paths() == [SELF]
    assert not rig.adapter.credential_blocked


def test_attested_token_rejected_by_the_project_read_is_credential_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "provider text"})

    rig = Rig(handler, attested=True)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "provider_credential_rejected"
    assert rig.paths() == [SELF, PROJECT]


def test_server_error_on_inspection_is_not_treated_as_unavailable() -> None:
    rig = Rig(lambda r: httpx.Response(500, json={}), attested=True)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert (raised.value.code, raised.value.reason) == ("git_provider_unavailable", "server_error")


# --- repeated inspection and change event -------------------------------------------------


def test_unchanged_inspection_records_no_event() -> None:
    rig = Rig(_router({}, token=_token("read_api")))
    first = rig.run(rig.adapter.inspect_credential())
    assert rig.adapter.credential_change_event is None
    second = rig.run(rig.adapter.inspect_credential(previous=first))
    assert second == first
    assert rig.adapter.credential_change_event is None
    assert rig.paths() == [SELF, SELF]


def test_changed_scopes_between_assessments_record_an_audit_event_payload() -> None:
    state: dict[str, object] = {"token": _token("read_api")}

    def handler(request: httpx.Request) -> httpx.Response:
        return _ok(state["token"])

    first_rig = Rig(handler)
    first = first_rig.run(first_rig.adapter.inspect_credential())

    state["token"] = _token("read_api", "read_repository")
    rig = Rig(handler)
    changed = rig.run(rig.adapter.inspect_credential(previous=first))
    assert changed.scopes == ("read_api", "read_repository")
    assert rig.adapter.credential_change_event == {
        "action": "credential_check_changed",
        "provider_id": "gitlab",
        "provider_instance": "gitlab-com",
        "previous_result": "read_only_verified",
        "previous_method": "gitlab_token_self",
        "previous_scopes": ["read_api"],
        "new_result": "read_only_verified",
        "new_method": "gitlab_token_self",
        "new_scopes": ["read_api", "read_repository"],
    }


def test_newly_detected_write_scope_fails_before_any_read_and_records_the_change() -> None:
    previous = CredentialCheck("read_only_verified", "gitlab_token_self", ("read_api",))
    rig = Rig(_router({PROJECT: _project_body()}, token=_token("read_api", "api")))
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.inspect_credential(previous=previous))
    assert raised.value.code == "credential_write_scope_detected"
    event = rig.adapter.credential_change_event
    assert event is not None
    assert (event["previous_result"], event["new_result"]) == (
        "read_only_verified",
        "credential_write_scope_detected",
    )
    assert event["new_scopes"] == ["api"]
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.get_repository(NAME))
    assert rig.paths() == [SELF]


def test_change_from_verified_to_attested_is_recorded() -> None:
    previous = CredentialCheck("read_only_verified", "gitlab_token_self", ("read_api",))
    rig = Rig(_inspection_down(404), attested=True)
    rig.run(rig.adapter.inspect_credential(previous=previous))
    event = rig.adapter.credential_change_event
    assert event is not None and event["new_result"] == "scope_undetectable_attested"


# --- rate limits --------------------------------------------------------------------------


def test_429_with_retry_after_is_rate_limited_and_exposes_the_wait() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return httpx.Response(429, json={"message": "provider text"}, headers={"retry-after": "7"})

    rig = Rig(handler)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "git_provider_rate_limited"
    assert raised.value.retry_after_seconds == 7
    assert "provider text" not in str(raised.value)


def test_remaining_zero_with_a_distant_reset_fails_without_another_request() -> None:
    reset = str(int(WALL) + 3600)
    limits = {"ratelimit-limit": "600", "ratelimit-remaining": "0", "ratelimit-reset": reset}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return _ok(_project_body(), **limits)

    rig = Rig(handler)
    rig.run(rig.adapter.get_repository(NAME))
    count = len(rig.requests)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == "git_provider_rate_limited"
    assert len(rig.requests) == count
    info = rig.run(rig.adapter.get_rate_limit())
    assert (info.limit, info.remaining, info.source) == (600, 0, "response_headers")
    assert info.reset_at is not None


def test_rate_limit_is_unknown_without_headers() -> None:
    rig = Rig(_router({PROJECT: _project_body()}))
    rig.run(rig.adapter.get_repository(NAME))
    info = rig.run(rig.adapter.get_rate_limit())
    assert (info.limit, info.remaining, info.reset_at, info.source) == (
        None,
        None,
        None,
        "unknown",
    )


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (403, "repository_not_accessible"),
        (404, "repository_not_accessible"),
        (302, "git_provider_unavailable"),
    ],
)
def test_project_statuses_map_to_codes_without_provider_text(status: int, code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == SELF:
            return _ok(_token("read_api"))
        return httpx.Response(status, json={"message": "provider secret text"})

    rig = Rig(handler)
    with pytest.raises(ProviderError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert raised.value.code == code
    assert "provider secret text" not in str(raised.value)


# --- credential never in outputs ----------------------------------------------------------


def test_token_is_only_in_the_private_token_header() -> None:
    rig = Rig(_router({PROJECT: _project_body()}, token=_token("read_api", "api")))
    with pytest.raises(CredentialRejectedError) as raised:
        rig.run(rig.adapter.get_repository(NAME))
    assert rig.requests[0].headers["private-token"] == CANARY
    assert CANARY not in str(rig.requests[0].url)
    texts = (
        str(raised.value),
        repr(raised.value),
        repr(vars(raised.value)),
        repr(rig.adapter.credential_blocked),
        repr(rig.adapter.credential_check),
        repr(rig.adapter.credential_change_event),
        repr(rig.adapter.limitations),
    )
    assert all(CANARY not in text for text in texts)


def test_event_and_check_hold_scope_names_only() -> None:
    previous = CredentialCheck("read_only_verified", "gitlab_token_self", ("read_api",))
    rig = Rig(_router({}, token=_token("read_api", "api")))
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.inspect_credential(previous=previous))
    assert CANARY not in repr(rig.adapter.credential_change_event)
