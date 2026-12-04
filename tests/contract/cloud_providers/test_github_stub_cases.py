"""GitHub cases against the Stub_Provider_Server (R2.19, R24.9, R25.5, R3.4; task 29.4).

Credential scope, rate limit and truncated tree through ``ProviderFactory`` and the real
``ProviderHttpClient`` over loopback. Bodies are synthetic; none of this is a live check.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from zogo_cloud.providers.credential import CredentialCheck
from zogo_cloud.providers.http_client import ProviderError
from zogo_cloud.providers.models import CredentialRejectedError

from tests.contract.cloud_providers.provider_harness import (
    COMMIT,
    FULL_NAME,
    WALL,
    Knobs,
    Rig,
    github_handler,
)

Network = Callable[..., Rig]


def _repo(rig: Rig) -> None:
    rig.run(rig.adapter.get_repository(FULL_NAME))


@pytest.mark.parametrize("scopes", ["repo", "public_repo", "admin:org", "read:org, repo"])
def test_classic_write_scope_is_rejected_and_the_credential_is_never_sent_again(
    network: Network, scopes: str
) -> None:
    rig = network("github", github_handler(Knobs(github_scopes=scopes)))
    with pytest.raises(CredentialRejectedError) as raised:
        _repo(rig)
    assert raised.value.code == "credential_write_scope_detected"
    assert raised.value.scopes and all(not s.startswith("read:") for s in raised.value.scopes)
    assert rig.adapter.credential_blocked
    assert len(rig.stub.requests) == 1
    with pytest.raises(CredentialRejectedError):
        rig.run(rig.adapter.resolve_ref(FULL_NAME, "main"))
    assert len(rig.stub.requests) == 1


@pytest.mark.parametrize("scopes", ["read:org", "read:org, read:user", ""])
def test_read_only_or_empty_scope_list_is_verified(network: Network, scopes: str) -> None:
    rig = network("github", github_handler(Knobs(github_scopes=scopes)))
    _repo(rig)
    check = rig.adapter.credential_check
    assert check is not None and check.result == "read_only_verified"
    assert check.method == "x_oauth_scopes"


def test_fine_grained_token_is_accepted_only_with_the_attestation(network: Network) -> None:
    handler = github_handler(Knobs(github_scopes=None))  # no X-OAuth-Scopes header
    attested = network("github", handler, attested=True)
    _repo(attested)
    assert attested.adapter.credential_check == CredentialCheck(
        "scope_undetectable_attested", "attestation"
    )
    unattested = network("github", handler, attested=False)
    with pytest.raises(CredentialRejectedError) as raised:
        _repo(unattested)
    assert raised.value.code == "credential_scope_unverifiable"
    assert not unattested.adapter.credential_blocked


def test_exhausted_rate_limit_with_a_far_reset_fails_without_another_request(
    network: Network,
) -> None:
    reset = str(int(WALL) + 3600)
    limits = {"x-ratelimit-limit": "60", "x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}
    inner = github_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        response = inner(request)
        response.headers.update(limits)
        return response

    rig = network("github", handler)
    _repo(rig)
    sent = len(rig.stub.requests)
    with pytest.raises(ProviderError) as raised:
        _repo(rig)
    assert raised.value.code == "git_provider_rate_limited"
    assert len(rig.stub.requests) == sent


@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (429, {"retry-after": "7"}),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(WALL) + 3600)}),
    ],
)
def test_rate_limited_responses_map_to_one_code_without_provider_text(
    network: Network, status: int, headers: dict[str, str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"message": "provider secret text"}, headers=headers)

    rig = network("github", handler)
    with pytest.raises(ProviderError) as raised:
        _repo(rig)
    assert raised.value.code == "git_provider_rate_limited"
    assert "provider secret text" not in str(raised.value)


def test_truncated_tree_is_reported_and_is_repository_too_large(network: Network) -> None:
    rig = network("github", github_handler(Knobs(truncated=True)))
    listing = rig.run(rig.adapter.list_tree(FULL_NAME, COMMIT))
    assert listing.truncated is True and listing.entries  # the entries are not used
    with pytest.raises(ProviderError) as raised:
        listing.ensure_complete()
    assert raised.value.code == "repository_too_large"
    complete = network("github", github_handler())
    done = complete.run(complete.adapter.list_tree(FULL_NAME, COMMIT))
    assert done.ensure_complete() is done
