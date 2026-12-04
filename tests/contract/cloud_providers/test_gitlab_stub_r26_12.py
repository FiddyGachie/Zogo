"""The 19 GitLab cases of R26.12 against the Stub_Provider_Server (task 29.4).

Each case runs ``ProviderFactory`` -> ``GitLabAdapter`` -> real ``ProviderHttpClient`` -> a
loopback ``StubProviderServer``. ``R26_12_CASES`` maps every case of the requirement to its test,
and a test fails when the map and the module disagree. Bodies are synthetic; GitLab behaviour is
not verified live (probes P7 and P9 are open).
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from zogo_cloud.providers.credential import CredentialCheck
from zogo_cloud.providers.full_names import FullNameError
from zogo_cloud.providers.gitlab import CREDENTIAL_SCOPE_UNVERIFIED
from zogo_cloud.providers.http_client import ProviderError
from zogo_cloud.providers.models import CredentialRejectedError

from tests.contract.cloud_providers.provider_harness import (
    COMMIT,
    FULL_NAME,
    GITLAB_PROJECT,
    GITLAB_SELF,
    WALL,
    Knobs,
    Rig,
    gitlab_handler,
)

Network = Callable[..., Rig]

R26_12_CASES: tuple[tuple[int, str, str], ...] = (
    (1, "token with only read_api", "test_case_01_read_api_only"),
    (2, "token with api", "test_case_02_api_scope"),
    (3, "token with read_repository and write_repository", "test_case_03_write_repository"),
    (4, "token with an unknown scope", "test_case_04_unknown_scope"),
    (5, "empty scope list", "test_case_05_empty_scope_list"),
    (6, "revoked token", "test_case_06_revoked_token"),
    (7, "expired token", "test_case_07_expired_token"),
    (8, "inspection unavailable with attestation", "test_case_08_unavailable_attested"),
    (9, "inspection unavailable without attestation", "test_case_09_unavailable_unattested"),
    (10, "nested group path of 21 segments", "test_case_10_path_of_21_segments"),
    (11, "22-segment path", "test_case_11_path_of_22_segments"),
    (12, "path with an encoded slash", "test_case_12_encoded_slash"),
    (13, "429 with Retry-After", "test_case_13_429_with_retry_after"),
    (14, "RateLimit-Remaining 0 with a distant reset", "test_case_14_remaining_zero_distant_reset"),
    (15, "second page of tree entries through X-Next-Page", "test_case_15_second_tree_page"),
    (16, "commit entry", "test_case_16_commit_entry"),
    (17, "120000 entry", "test_case_17_symlink_mode_entry"),
    (18, "empty repository", "test_case_18_empty_repository"),
    (19, "internal visibility", "test_case_19_internal_visibility"),
)


def _token(*scopes: str, **extra: object) -> dict[str, object]:
    return {"scopes": list(scopes), "active": True, "revoked": False, "expires_at": None, **extra}


def _rig(network: Network, token: dict[str, object], **options: object) -> Rig:
    return network("gitlab", gitlab_handler(Knobs(gitlab_token=token)), **options)


def _read(rig: Rig) -> None:
    rig.run(rig.adapter.get_repository(FULL_NAME))


def _paths(rig: Rig) -> list[str]:
    return rig.stub.paths


def _entry(kind: str = "blob", mode: str = "100644", n: int = 0) -> dict[str, str]:
    return {"id": f"{n:040x}", "name": f"f{n}", "type": kind, "path": f"f{n}", "mode": mode}


def _tree_handler(items: list[dict[str, str]], **headers: str) -> Callable[..., httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_SELF.encode():
            return httpx.Response(200, json=_token("read_api"))
        return httpx.Response(200, json=items, headers=headers)

    return handler


# --- scope table (cases 1 to 9) ------------------------------------------------------------------


def test_case_01_read_api_only(network: Network) -> None:
    rig = _rig(network, _token("read_api"))
    _read(rig)
    assert rig.adapter.credential_check == CredentialCheck(
        "read_only_verified", "gitlab_token_self", ("read_api",)
    )
    assert rig.adapter.limitations == ()
    assert _paths(rig) == [GITLAB_SELF, GITLAB_PROJECT]  # inspection first, once


def test_case_02_api_scope(network: Network) -> None:
    rig = _rig(network, _token("api"))
    with pytest.raises(CredentialRejectedError) as raised:
        _read(rig)
    assert (raised.value.code, raised.value.scopes) == ("credential_write_scope_detected", ("api",))
    assert _paths(rig) == [GITLAB_SELF]  # nothing was read with the credential
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.resolve_ref(FULL_NAME, "main"))
    assert _paths(rig) == [GITLAB_SELF]  # and nothing is sent again
    assert rig.adapter.credential_blocked


def test_case_03_write_repository(network: Network) -> None:
    rig = _rig(network, _token("read_repository", "write_repository"))
    with pytest.raises(CredentialRejectedError) as raised:
        _read(rig)
    assert raised.value.code == "credential_write_scope_detected"
    assert raised.value.scopes == ("write_repository",)
    assert _paths(rig) == [GITLAB_SELF]


def test_case_04_unknown_scope(network: Network) -> None:
    rig = _rig(network, _token("read_api", "frobnicate"))
    with pytest.raises(CredentialRejectedError) as raised:
        _read(rig)
    assert (raised.value.code, raised.value.scopes) == (
        "credential_write_scope_detected",
        ("frobnicate",),
    )
    assert _paths(rig) == [GITLAB_SELF]


def test_case_05_empty_scope_list(network: Network) -> None:
    unattested = _rig(network, _token())
    with pytest.raises(CredentialRejectedError) as raised:
        _read(unattested)
    assert raised.value.code == "credential_scope_unverifiable"
    assert _paths(unattested) == [GITLAB_SELF] and not unattested.adapter.credential_blocked
    attested = _rig(network, _token(), attested=True)
    _read(attested)
    assert attested.adapter.credential_check == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    assert attested.adapter.limitations == (CREDENTIAL_SCOPE_UNVERIFIED,)


@pytest.mark.parametrize(
    "token", [_token("read_api", revoked=True), _token("read_api", active=False)]
)
def test_case_06_revoked_token(network: Network, token: dict[str, object]) -> None:
    rig = _rig(network, token, attested=True)  # attestation never rescues a rejected token
    with pytest.raises(ProviderError) as raised:
        _read(rig)
    assert raised.value.code == "provider_credential_rejected"
    assert _paths(rig) == [GITLAB_SELF]


def test_case_07_expired_token(network: Network) -> None:
    rig = _rig(network, _token("read_api", expires_at="2000-01-01"), attested=True)
    with pytest.raises(ProviderError) as raised:
        _read(rig)
    assert raised.value.code == "provider_credential_rejected"
    assert _paths(rig) == [GITLAB_SELF]


def _inspection_down(status: int) -> Callable[..., httpx.Response]:
    inner = gitlab_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_SELF.encode():
            return httpx.Response(status, json={"message": "provider secret text"})
        return inner(request)

    return handler


@pytest.mark.parametrize("status", [404, 401, 403])
def test_case_08_unavailable_attested(network: Network, status: int) -> None:
    rig = network("gitlab", _inspection_down(status), attested=True)
    _read(rig)
    assert _paths(rig) == [GITLAB_SELF, GITLAB_PROJECT]
    assert rig.adapter.credential_check == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    assert rig.adapter.limitations == (CREDENTIAL_SCOPE_UNVERIFIED,)


@pytest.mark.parametrize("status", [404, 401, 403])
def test_case_09_unavailable_unattested(network: Network, status: int) -> None:
    rig = network("gitlab", _inspection_down(status), attested=False)
    with pytest.raises(CredentialRejectedError) as raised:
        _read(rig)
    assert raised.value.code == "credential_scope_unverifiable"
    assert "provider secret text" not in str(raised.value)
    assert _paths(rig) == [GITLAB_SELF] and not rig.adapter.credential_blocked


# --- project paths (cases 10 to 12) --------------------------------------------------------------


def test_case_10_path_of_21_segments(network: Network) -> None:
    name = "/".join(f"g{i}" for i in range(21))
    encoded = name.replace("/", "%2F")

    def handler(request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.decode("ascii")
        if raw == GITLAB_SELF:
            return httpx.Response(200, json=_token("read_api"))
        assert raw == f"/api/v4/projects/{encoded}"  # one segment on the wire (probe P7 pending)
        return httpx.Response(
            200,
            json={"path_with_namespace": name, "default_branch": "main", "visibility": "private"},
        )

    rig = network("gitlab", handler)
    assert rig.run(rig.adapter.get_repository(name)).full_name == name
    assert rig.stub.requests[-1].path == f"/api/v4/projects/{encoded}"


@pytest.mark.parametrize("name", ["/".join(f"g{i}" for i in range(22))])
def test_case_11_path_of_22_segments(network: Network, name: str) -> None:
    rig = network("gitlab", gitlab_handler())
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.get_repository(name))
    assert _paths(rig) == []  # rejected before any request, the inspection included


@pytest.mark.parametrize("name", ["a/b%2Fc", "a%2Fb/c", "a/b%2fc"])
def test_case_12_encoded_slash(network: Network, name: str) -> None:
    rig = network("gitlab", gitlab_handler())
    with pytest.raises(FullNameError):
        rig.run(rig.adapter.get_repository(name))
    assert _paths(rig) == []


# --- rate limits (cases 13 and 14) ---------------------------------------------------------------


def test_case_13_429_with_retry_after(network: Network) -> None:
    inner = gitlab_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_SELF.encode():
            return inner(request)
        return httpx.Response(
            429, json={"message": "provider secret text"}, headers={"retry-after": "7"}
        )

    rig = network("gitlab", handler)
    with pytest.raises(ProviderError) as raised:
        _read(rig)
    assert raised.value.code == "git_provider_rate_limited"
    assert raised.value.retry_after_seconds == 7
    assert "provider secret text" not in str(raised.value)


def test_case_14_remaining_zero_distant_reset(network: Network) -> None:
    inner = gitlab_handler()
    limits = {
        "ratelimit-limit": "600",
        "ratelimit-remaining": "0",
        "ratelimit-reset": str(int(WALL) + 3600),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        response = inner(request)
        if request.url.raw_path != GITLAB_SELF.encode():
            response.headers.update(limits)
        return response

    rig = network("gitlab", handler)
    _read(rig)
    sent = len(_paths(rig))
    with pytest.raises(ProviderError) as raised:
        _read(rig)
    assert raised.value.code == "git_provider_rate_limited"
    assert len(_paths(rig)) == sent  # failed without sending another request
    info = rig.run(rig.adapter.get_rate_limit())
    assert (info.limit, info.remaining, info.source) == (600, 0, "response_headers")
    assert info.reset_at is not None


# --- tree entries (cases 15 to 17) ---------------------------------------------------------------


def test_case_15_second_tree_page(network: Network) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_SELF.encode():
            return httpx.Response(200, json=_token("read_api"))
        if request.url.params["page"] == "1":
            hostile = {"x-next-page": "2", "link": '<http://127.0.0.1:1/x>; rel="next"'}
            return httpx.Response(200, json=[_entry(n=n) for n in range(100)], headers=hostile)
        return httpx.Response(200, json=[_entry(n=100 + n) for n in range(3)])

    rig = network("gitlab", handler)
    tree = rig.run(rig.adapter.list_tree(FULL_NAME, COMMIT))
    assert len(tree.entries) == 103 and tree.truncated is False
    pages = [parse_qs(urlsplit(r.target).query)["page"][0] for r in rig.stub.requests[1:]]
    assert pages == ["1", "2"]  # by page number; the Link header is never followed


def test_case_16_commit_entry(network: Network) -> None:
    rig = network("gitlab", _tree_handler([_entry("commit", "160000")]))
    (entry,) = rig.run(rig.adapter.list_tree(FULL_NAME, COMMIT)).entries
    assert (entry.type, entry.mode, entry.size) == ("commit", "160000", None)


def test_case_17_symlink_mode_entry(network: Network) -> None:
    rig = network("gitlab", _tree_handler([_entry("blob", "120000")]))
    (entry,) = rig.run(rig.adapter.list_tree(FULL_NAME, COMMIT)).entries
    assert (entry.type, entry.mode) == ("blob", "120000")  # kept as reported; the caller skips it


# --- empty repository and visibility (cases 18 and 19) -------------------------------------------


def test_case_18_empty_repository(network: Network) -> None:
    inner = gitlab_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_PROJECT.encode():
            return httpx.Response(
                200,
                json={
                    "path_with_namespace": FULL_NAME,
                    "default_branch": None,
                    "visibility": "private",
                },
            )
        if request.url.raw_path.split(b"?")[0].endswith(b"/repository/tree"):
            return httpx.Response(200, json=[])
        return inner(request)

    rig = network("gitlab", handler)
    with pytest.raises(ProviderError) as raised:
        _read(rig)
    assert raised.value.code == "assessment_commit_unresolved"  # no branch to assess
    tree = rig.run(rig.adapter.list_tree(FULL_NAME, COMMIT))
    assert tree.entries == () and tree.truncated is False


def test_case_19_internal_visibility(network: Network) -> None:
    inner = gitlab_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.raw_path == GITLAB_PROJECT.encode():
            return httpx.Response(
                200,
                json={
                    "path_with_namespace": FULL_NAME,
                    "default_branch": "main",
                    "visibility": "internal",
                },
            )
        return inner(request)

    rig = network("gitlab", handler)
    repo = rig.run(rig.adapter.get_repository(FULL_NAME))
    assert (repo.visibility, repo.private) == ("internal", True)  # not public


# --- traceability -------------------------------------------------------------------------


def test_every_r26_12_case_has_exactly_one_test() -> None:
    assert [number for number, _, _ in R26_12_CASES] == list(range(1, 20))
    names = [name for _, _, name in R26_12_CASES]
    assert len(set(names)) == 19
    assert all(callable(globals().get(name)) for name in names)
