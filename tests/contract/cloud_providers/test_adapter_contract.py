"""Shared provider contract suite (task 29.4, design: Testing Strategy, shared contract tests).

One parametrised suite over ``GitHubAdapter``, ``GitLabAdapter``, ``LocalFixtureAdapter`` and
``LocalCheckoutAdapter``, each built through ``ProviderFactory``. The two network providers talk
to an in-process ``StubProviderServer`` on ``127.0.0.1`` through the real ``ProviderHttpClient``;
the two local providers read a temporary tree. All provider bodies are synthetic.

Inapplicable items are not hidden: each is either asserted as the documented local behaviour or
skipped with a reason. The local adapters predate ``providers/models.py`` and return plain dicts;
that is asserted as the documented shape, not as a typed model.
"""

from __future__ import annotations

import hashlib
import logging
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel
from zogo_cloud.provider_errors import provider_error_to_api
from zogo_cloud.providers.http_client import ProviderError
from zogo_cloud.providers.local_checkout import LocalCheckoutError
from zogo_cloud.providers.models import (
    CredentialRejectedError,
    IssueRef,
    MarkerSearch,
    RateLimitInfo,
    RepositoryMetadata,
    TreeEntry,
    TreeListing,
    is_commit_sha,
)

from tests.contract.cloud_providers.provider_harness import (
    CANARY,
    COMMIT,
    FILES,
    Knobs,
    Rig,
    build_rig,
    git_blob_sha,
    github_handler,
    gitlab_handler,
    network_rig,
)

KINDS = ["github", "gitlab", "local_fixture", "local_checkout"]
NETWORK = ["github", "gitlab"]
MarkerRig = Callable[..., Rig]


def _issue(kind: str, number: int, text: str = "", *, pull_request: bool = False) -> dict[str, Any]:
    if kind == "github":
        body: dict[str, Any] = {
            "number": number,
            "state": "open",
            "title": "t",
            "html_url": f"https://example.invalid/{number}",
            "body": text,
        }
        if pull_request:
            body["pull_request"] = {"url": "https://example.invalid/pr"}
        return body
    return {
        "iid": number,
        "state": "opened",
        "title": "t",
        "web_url": f"https://example.invalid/{number}",
        "description": text,
    }


def _knobs(kind: str, **changes: Any) -> Knobs:
    base = Knobs(issues=(_issue(kind, 1, "has MARK"),))
    for name, value in changes.items():
        setattr(base, name, value)
    return base


@pytest.fixture(params=KINDS)
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MarkerRig]:
    """Build a rig; at teardown every request the stub saw must be a GET or a HEAD (R2.10)."""
    rigs: list[Rig] = []

    def _make(kind: str, knobs: Knobs | None = None, **extra: Any) -> Rig:
        rig = build_rig(kind, tmp_path, monkeypatch, knobs or _knobs(kind), **extra)
        rigs.append(rig)
        return rig

    yield _make
    try:
        for rig in rigs:
            assert rig.methods <= {"GET", "HEAD"}, rig.methods
    finally:
        for rig in rigs:
            rig.close()


def _ref(kind: str) -> str:
    return "HEAD" if kind == "local_checkout" else "main"


def _entries(listing: Any) -> list[tuple[str, str]]:
    if isinstance(listing, dict):
        return [(str(e["path"]), str(e["sha"])) for e in listing["entries"]]
    return [(e.path, e.blob_sha) for e in listing.entries]


def _truncated(listing: Any) -> bool:
    return bool(listing["truncated"] if isinstance(listing, dict) else listing.truncated)


async def _read_everything(rig: Rig) -> dict[str, Any]:
    """Every Protocol method once, outcomes (value or exception) by name."""
    adapter, name = rig.adapter, rig.full_name
    out: dict[str, Any] = {}

    async def step(label: str, call: Callable[[], Any]) -> None:
        try:
            out[label] = await call()
        except Exception as exc:
            out[label] = exc

    await step("get_repository", lambda: adapter.get_repository(name))
    await step("resolve_ref", lambda: adapter.resolve_ref(name, _ref(rig.kind)))
    commit = out["resolve_ref"]
    assert isinstance(commit, str)
    await step("list_tree", lambda: adapter.list_tree(name, commit))
    tree = out["list_tree"]
    assert not isinstance(tree, Exception)
    readme = dict(_entries(tree))["README.md"]
    await step("read_blob", lambda: adapter.read_blob(name, commit, readme))
    await step("find_issues_by_marker", lambda: adapter.find_issues_by_marker(name, "MARK"))
    await step("get_issue", lambda: adapter.get_issue(name, 1))
    await step("get_rate_limit", lambda: adapter.get_rate_limit())
    return out


def _code(error: BaseException) -> str:
    return str(getattr(error, "code", ""))


# --- 1. only GET and HEAD ------------------------------------------------------------------------


def test_only_get_and_head_reach_the_transport(kind: str, make: MarkerRig) -> None:
    rig = make(kind)
    outcomes = rig.run(_read_everything(rig))
    for write_name in ("create_issue", "post", "put", "patch", "delete", "write", "update"):
        assert not hasattr(rig.adapter, write_name)
    if rig.is_network:
        assert rig.methods and rig.methods <= {"GET", "HEAD"}
        assert [n for n, v in outcomes.items() if isinstance(v, Exception)] == []
        return
    # Local providers have no transport: nothing is sent, and the working tree stays unchanged.
    assert rig.methods == set()
    failed = {n: v for n, v in outcomes.items() if isinstance(v, Exception)}
    if kind == "local_checkout":
        assert set(failed) == {"get_issue"}  # documented: a checkout has no issues
        assert _code(failed["get_issue"]) == "repository_not_accessible"
        assert rig.root is not None
        assert {p.name: p.read_bytes() for p in rig.root.glob("*.md")} == {
            "README.md": FILES["README.md"]
        }
    else:
        assert failed == {}


@pytest.mark.parametrize("provider", NETWORK)
def test_client_refuses_every_other_method_and_forwards_head(
    provider: str, make: MarkerRig
) -> None:
    rig = make(provider)
    assert rig.client is not None
    ep = rig.adapter._ep  # noqa: SLF001 - the endpoint is the unit under contract here
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        with pytest.raises(ValueError):
            rig.run(rig.client.request(method, ep, ("repos", "octo", "repo")))
    assert rig.methods == set()  # refused before the transport
    segments = (
        ("repos", "octo", "repo")
        if provider == "github"
        else ("api", "v4", "personal_access_tokens", "self")
    )
    rig.run(rig.client.head(ep, segments))
    rig.run(rig.client.get(ep, segments))
    assert rig.methods == {"GET", "HEAD"}


def test_local_providers_have_no_transport_to_refuse_methods() -> None:
    pytest.skip("local_fixture and local_checkout send no request: nothing reaches a transport")


# --- 2. typed models ----------------------------------------------------------------------------


def test_results_are_typed_models(kind: str, make: MarkerRig) -> None:
    rig = make(kind)
    out = rig.run(_read_everything(rig))
    if rig.is_network:
        assert isinstance(out["get_repository"], RepositoryMetadata)
        listing = out["list_tree"]
        assert isinstance(listing, TreeListing)
        assert listing.entries and all(isinstance(e, TreeEntry) for e in listing.entries)
        assert isinstance(out["read_blob"], bytes)
        found = out["find_issues_by_marker"]
        assert isinstance(found, MarkerSearch) and all(
            isinstance(i, IssueRef) for i in found.issues
        )
        assert isinstance(out["get_issue"], IssueRef)
        assert isinstance(out["get_rate_limit"], RateLimitInfo)
        for value in out.values():
            assert isinstance(value, BaseModel | bytes | str)  # never raw provider JSON
        return
    # Documented local behaviour: plain dicts with fixed keys (no typed model yet).
    repo = out["get_repository"]
    assert {"full_name", "default_branch", "visibility"} <= set(repo)
    tree = out["list_tree"]
    assert set(tree) >= {"truncated", "entries"} and tree["truncated"] is False
    assert all({"path", "mode", "sha"} <= set(e) for e in tree["entries"])
    assert isinstance(out["read_blob"], bytes) and out["read_blob"]
    assert out["find_issues_by_marker"] == []
    assert isinstance(out["get_rate_limit"], dict)


# --- 3. Commit_SHA -------------------------------------------------------------------------------


def test_commit_sha_is_40_lowercase_hex(kind: str, make: MarkerRig) -> None:
    rig = make(kind)
    sha = rig.run(rig.adapter.resolve_ref(rig.full_name, _ref(kind)))
    assert is_commit_sha(sha)
    assert len(sha) == 40 and sha == sha.lower()
    if rig.is_network or kind == "local_checkout":
        assert sha == COMMIT


def test_malformed_commit_from_the_provider_is_unresolved(kind: str, make: MarkerRig) -> None:
    if kind == "local_fixture":
        pytest.skip(
            "the fixture derives its Commit_SHA from sha1 of the ref: it cannot be malformed"
        )
    for bad in ("A" * 40, "a" * 39, "a" * 41, "g" * 40, ""):
        rig = make(kind, _knobs(kind, commit_value=bad))
        with pytest.raises((ProviderError, LocalCheckoutError)) as raised:
            rig.run(rig.adapter.resolve_ref(rig.full_name, _ref(kind)))
        assert _code(raised.value) == "assessment_commit_unresolved"


# --- 4. truncated or oversized listing -----------------------------------------------------------


def test_truncated_or_oversized_listing_is_repository_too_large(kind: str, make: MarkerRig) -> None:
    if kind == "local_fixture":
        rig = make(kind)
        tree = rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
        # Documented: the fixture listing has no limit and is always complete.
        assert tree["truncated"] is False
        return
    if kind == "local_checkout":
        rig = make(kind, max_files=1)  # three files exceed the file cap
        with pytest.raises(LocalCheckoutError) as too_big:
            rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
        assert too_big.value.code == "repository_too_large"
        return
    extra = {"ZOGO_CLOUD_GIT_MAX_PAGES": "1"} if kind == "gitlab" else None
    rig = make(kind, _knobs(kind, truncated=True), settings_extra=extra)
    listing = rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
    assert listing.truncated is True  # GitHub: truncated flag; GitLab: page cap reached
    with pytest.raises(ProviderError) as raised:
        listing.ensure_complete()
    assert raised.value.code == "repository_too_large"


def test_a_complete_listing_is_not_truncated(kind: str, make: MarkerRig) -> None:
    rig = make(kind)
    listing = rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
    assert _truncated(listing) is False
    assert sorted(path for path, _ in _entries(listing)) == sorted(FILES)


# --- 5. blob identifier recomputation -----------------------------------------------------------


def test_blob_identifier_is_recomputed(kind: str, make: MarkerRig) -> None:
    rig = make(kind, _knobs(kind, served_blob=lambda data: data + b"tamper"))
    tree = rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
    blob = dict(_entries(tree))["README.md"]
    if rig.is_network:
        with pytest.raises(ProviderError) as raised:
            rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
        assert (raised.value.code, raised.value.reason) == (
            "git_provider_unavailable",
            "unexpected_response",
        )
        honest = make(kind)
        honest_tree = honest.run(honest.adapter.list_tree(honest.full_name, COMMIT))
        honest_id = dict(_entries(honest_tree))["README.md"]
        data = honest.run(honest.adapter.read_blob(honest.full_name, COMMIT, honest_id))
        assert data == FILES["README.md"] and git_blob_sha(data) == honest_id
        return
    if kind == "local_checkout":
        data = rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
        assert data == FILES["README.md"] and git_blob_sha(data) == blob
        assert rig.root is not None
        (rig.root / "README.md").write_bytes(b"changed after listing\n")
        with pytest.raises(LocalCheckoutError) as tampered:
            rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
        assert (tampered.value.code, tampered.value.reason) == (
            "git_provider_unavailable",
            "unexpected_response",
        )
        return
    # Documented: the fixture looks a file up by the sha1 of its bytes, so the id always matches.
    data = rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
    assert hashlib.sha1(data, usedforsecurity=False).hexdigest() == blob  # noqa: S324


# --- 6. a pull request is not an issue ----------------------------------------------------------


def test_pull_request_is_not_an_issue(kind: str, make: MarkerRig) -> None:
    issues = (
        _issue(kind, 1, "MARK issue"),
        _issue(kind, 2, "MARK in a pull request", pull_request=True),
    )
    rig = make(kind, _knobs(kind, issues=issues))
    name = rig.full_name
    found = rig.run(rig.adapter.find_issues_by_marker(name, "MARK"))
    if kind == "github":
        assert [i.number for i in found.issues] == [1]
        assert rig.run(rig.adapter.get_issue(name, 2)) is None
        assert isinstance(rig.run(rig.adapter.get_issue(name, 1)), IssueRef)
    elif kind == "gitlab":
        # GitLab keeps merge requests on their own endpoint, which the adapter never reads.
        assert [i.number for i in found.issues] == [1, 2]
        assert not any("merge_requests" in path for path in rig.stub.paths)
        assert all("/issues" in p for p in rig.stub.paths if "/projects/" in p)
    elif kind == "local_fixture":
        assert found == []  # documented: no issue tracker, therefore no pull requests either
    else:
        assert found == []
        with pytest.raises(LocalCheckoutError) as raised:
            rig.run(rig.adapter.get_issue(name, 2))
        assert raised.value.code == "repository_not_accessible"


# --- 7. marker search window flag ---------------------------------------------------------------


def test_marker_window_flag(kind: str, make: MarkerRig) -> None:
    if kind in {"local_fixture", "local_checkout"}:
        rig = make(kind)
        # Documented: local providers hold no issues, so there is no page window to exhaust.
        assert rig.run(rig.adapter.find_issues_by_marker(rig.full_name, "MARK")) == []
        return
    full = tuple(_issue(kind, n, "no match") for n in range(1, 101))
    exhausted = make(kind, _knobs(kind, issues=full, repeat_pages=True))
    result = exhausted.run(exhausted.adapter.find_issues_by_marker(exhausted.full_name, "MARK"))
    assert result.window_exhausted is True and result.issues == ()
    pages = [p for p in exhausted.stub.paths if p.endswith("/issues")]
    assert len(pages) == exhausted.settings.git_marker_search_pages
    short = make(kind, _knobs(kind, issues=(_issue(kind, 1, "MARK"), _issue(kind, 2, "other"))))
    result = short.run(short.adapter.find_issues_by_marker(short.full_name, "MARK"))
    assert result.window_exhausted is False
    assert [i.number for i in result.issues] == [1]


# --- 8. unknown file and inaccessible file: one error shape -------------------------------------


def test_unknown_and_inaccessible_file_give_one_error_shape(kind: str, make: MarkerRig) -> None:
    unknown = "f" * 40
    readme = git_blob_sha(FILES["README.md"])
    if kind == "local_fixture":
        rig = make(kind)
        # Documented: the fixture has no error state; an unknown id is an empty read.
        assert rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, unknown)) == b""
        return
    if kind == "local_checkout":
        rig = make(kind)
        rig.run(rig.adapter.list_tree(rig.full_name, COMMIT))
        env_id = git_blob_sha(f"TOKEN={CANARY}\n".encode())  # an excluded file: never listed
        errors: list[LocalCheckoutError] = []
        for blob in (unknown, env_id):
            with pytest.raises(LocalCheckoutError) as local_raised:
                rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
            errors.append(local_raised.value)
        first, second = errors
        assert (type(first), first.code, first.reason, str(first)) == (
            type(second),
            second.code,
            second.reason,
            str(second),
        )
        assert CANARY not in repr((first.args, second.args))
        return
    rig = make(kind, _knobs(kind, denied_blobs=frozenset({readme})))
    raised_errors: list[ProviderError] = []
    for blob in (unknown, readme):  # 404 for the unknown id, 403 for the inaccessible one
        with pytest.raises(ProviderError) as raised:
            rig.run(rig.adapter.read_blob(rig.full_name, COMMIT, blob))
        raised_errors.append(raised.value)
    not_found, forbidden = raised_errors
    assert {e.http_status for e in raised_errors} == {403, 404}
    assert (type(not_found), not_found.code, not_found.reason, str(not_found)) == (
        type(forbidden),
        forbidden.code,
        forbidden.reason,
        str(forbidden),
    )
    assert not_found.code == "repository_not_accessible"
    mapped = [provider_error_to_api(e) for e in raised_errors]
    assert len({(m.code, m.status_code, m.message, repr(m.details)) for m in mapped}) == 1


# --- 9. no token in any captured output ---------------------------------------------------------


def _texts(value: object) -> list[str]:
    """Every string form of a result or an exception, including its cause chain."""
    texts = [repr(value)]
    if isinstance(value, BaseModel):
        texts.append(value.model_dump_json())
    if isinstance(value, BaseException):
        texts += [str(value), repr(value.args), repr(vars(value))]
        texts += traceback.format_exception(value)
        for chained in (value.__cause__, value.__context__):
            if chained is not None:
                texts += _texts(chained)
    return texts


def _failing_handler(kind: str, status: int) -> Callable[[httpx.Request], httpx.Response]:
    """A provider that answers every request with ``status`` and echoes the token in its body."""

    def handler(request: httpx.Request) -> httpx.Response:
        if kind == "gitlab" and request.url.raw_path == b"/api/v4/personal_access_tokens/self":
            return httpx.Response(200, json=Knobs().gitlab_token)
        return httpx.Response(status, json={"message": f"provider echoes {CANARY}"})

    return handler


def test_no_token_in_any_captured_output(
    kind: str, make: MarkerRig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    rig = make(kind)
    captured: list[str] = []
    for value in rig.run(_read_everything(rig)).values():
        captured += _texts(value)
    others: list[Rig] = []
    try:
        if rig.is_network:
            for status in (401, 403, 404, 429, 500):
                failing = network_rig(kind, _failing_handler(kind, status))
                others.append(failing)
                with pytest.raises(ProviderError) as raised:
                    failing.run(failing.adapter.get_repository(failing.full_name))
                captured += _texts(raised.value) + [
                    repr(provider_error_to_api(raised.value).details)
                ]
            scoped = Knobs(github_scopes="repo", gitlab_token={"scopes": ["api"], "active": True})
            handler = github_handler(scoped) if kind == "github" else gitlab_handler(scoped)
            write = network_rig(kind, handler)
            others.append(write)
            with pytest.raises(CredentialRejectedError) as rejected:
                write.run(write.adapter.get_repository(write.full_name))
            captured += _texts(rejected.value)
            sent = [v for r in rig.stub.requests for v in r.headers.values()]
            assert any(CANARY in value for value in sent), "the stub never saw the token"
        else:
            if kind == "local_checkout":
                with pytest.raises(LocalCheckoutError) as wrong_name:
                    rig.run(rig.adapter.read_blob("local/other", COMMIT, "f" * 40))
                captured += _texts(wrong_name.value)
            if rig.root is not None:
                assert CANARY in (rig.root / ".env").read_text(encoding="utf-8")
    finally:
        for other in others:
            assert other.methods <= {"GET", "HEAD"}
            other.close()
    records = [f"{r.getMessage()} {r.args!r} {r.exc_text}" for r in caplog.records]
    assert CANARY not in "\n".join(captured), "token in a model, result or exception"
    assert CANARY not in caplog.text and CANARY not in "\n".join(records), "token in a log record"
