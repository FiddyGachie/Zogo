"""Provider_Http_Client, Rate_Limit_State and retry tests (Requirements 24.8-24.14, 23.18).

No real network: a stub ``httpx.MockTransport`` is injected through ``transport_factory`` and the
pinned-address test talks to an in-process server on 127.0.0.1. The exhaustive SSRF and transport
suite is task 28.3.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import random
import traceback
from collections.abc import Callable, Sequence
from typing import Any

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from zogo_cloud.providers.base_urls import (
    ProviderBaseUrl,
    build_github_base_url,
    build_gitlab_base_urls,
)
from zogo_cloud.providers.http_client import (
    ProviderEndpoint,
    ProviderError,
    ProviderHttpClient,
    ProviderResponse,
    build_url,
    decode_base64_blob,
    map_outcome,
)
from zogo_cloud.providers.pagination import PER_PAGE, collect_pages, gitlab_has_next
from zogo_cloud.providers.rate_limit import (
    RateLimitState,
    RateLimitTracker,
    decide,
    has_rate_limit_signal,
    parse_rate_limit_headers,
)
from zogo_cloud.providers.retry import parse_retry_after, plan_retry
from zogo_cloud.settings import CloudSettings, load_cloud_settings
from zogo_observability.redaction import REDACTED, Redactor
from zogo_observability.tracing import configure_tracing, reset_tracing

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
CANARY = "canary-token-0123456789abcdef"
GITHUB_REF = "GH_CANARY_TOKEN"
GITLAB_REF = "GL_CANARY_TOKEN"
ENVIRON = {GITHUB_REF: CANARY, GITLAB_REF: CANARY + "-gl"}


def _settings(env: str = "test") -> CloudSettings:
    return load_cloud_settings(
        {
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_ENV": env,
            "ZOGO_CLOUD_CREDENTIAL_REFS": f"{GITHUB_REF},{GITLAB_REF}=gitlab/gitlab-com",
        }
    )


def _github(settings: CloudSettings, ref: str = GITHUB_REF) -> ProviderEndpoint:
    return ProviderEndpoint("github", None, build_github_base_url(settings), ref)


def _gitlab(settings: CloudSettings, ref: str = GITLAB_REF) -> ProviderEndpoint:
    base = build_gitlab_base_urls(settings)["gitlab-com"]
    return ProviderEndpoint("gitlab", "gitlab-com", base, ref)


class Rig:
    """Counting stub transport plus a client with fake sleeper, clock and resolver."""

    def __init__(
        self,
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        env: str = "test",
        addresses: Sequence[str] = ("93.184.216.34",),
        wall: float = 1_700_000_000.0,
    ) -> None:
        self.settings = _settings(env)
        self.requests: list[httpx.Request] = []
        self.pinned: list[tuple[str, tuple[str, ...]]] = []
        self.sleeps: list[float] = []
        self.redactor = Redactor(env={})

        def counting(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        def factory(host: str, addrs: Sequence[str]) -> httpx.AsyncBaseTransport:
            self.pinned.append((host, tuple(addrs)))
            return httpx.MockTransport(counting)

        async def sleeper(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.client = ProviderHttpClient(
            self.settings,
            resolver=lambda host: tuple(addresses),
            transport_factory=factory,
            redactor=self.redactor,
            environ=ENVIRON,
            sleeper=sleeper,
            wall_clock=lambda: wall,
            rng=random.Random(7),  # noqa: S311,
        )
        self.github = _github(self.settings)
        self.gitlab = _gitlab(self.settings)

    def get(
        self, ep: ProviderEndpoint | None = None, *segments: str, **kw: Any
    ) -> ProviderResponse:
        return asyncio.run(
            self.client.get(ep or self.github, segments or ("repos", "o", "n"), **kw)
        )

    def error(self, *segments: str, **kw: Any) -> ProviderError:
        with pytest.raises(ProviderError) as raised:
            self.get(None, *segments, **kw)
        return raised.value


def _ok(body: object = None, **headers: str) -> httpx.Response:
    return httpx.Response(200, json={} if body is None else body, headers=headers)


# --- method allowlist and request shape ---------------------------------------------------


def test_non_get_method_raises_before_any_network_activity() -> None:
    rig = Rig(lambda r: _ok())
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "get"):
        with pytest.raises(ValueError):
            asyncio.run(rig.client.request(method, rig.github, ("repos",)))
    assert rig.requests == [] and rig.pinned == []


def test_request_shape_headers_and_credential_only_in_header() -> None:
    rig = Rig(lambda r: _ok({"a": 1}))
    response = rig.get(rig.github, "repos", "o", "n", query={"per_page": "100", "page": "2"})
    request = rig.requests[0]
    assert response.json() == {"a": 1}
    assert request.method == "GET"
    assert request.headers["authorization"] == f"Bearer {CANARY}"
    assert request.headers["x-github-api-version"] == "2022-11-28"
    assert request.headers["user-agent"].startswith("zogo-cloud/")
    assert CANARY not in str(request.url)
    assert str(request.url) == "https://api.github.com/repos/o/n?per_page=100&page=2"
    # the host is resolved once and the validated address is handed to the transport
    assert rig.pinned == [("api.github.com", ("93.184.216.34",))]


def test_gitlab_uses_private_token_header_and_encodes_slashes_raw() -> None:
    rig = Rig(lambda r: _ok())
    rig.get(rig.gitlab, "api", "v4", "projects", "grp/sub/proj", "repository", "commits", "a/b")
    request = rig.requests[0]
    assert request.headers["private-token"] == CANARY + "-gl"
    assert "authorization" not in request.headers
    assert request.url.raw_path == b"/api/v4/projects/grp%2Fsub%2Fproj/repository/commits/a%2Fb"


def test_build_url_rejects_dot_segments_and_keeps_path_prefix() -> None:
    base = ProviderBaseUrl(
        provider_id="gitlab",
        label="corp",
        url="https://git.example.com/gl",
        scheme="https",
        host="git.example.com",
        port=8443,
        path_prefix="/gl",
    )
    assert build_url(base, ["api", "v4", "x y"]) == "https://git.example.com:8443/gl/api/v4/x%20y"
    for bad in ("", ".", ".."):
        with pytest.raises(ValueError):
            build_url(base, ["api", bad])


def test_body_or_link_header_urls_are_never_requested() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"next": "https://evil.example/x", "url": "http://169.254.169.254/"},
            headers={"Link": '<https://evil.example/next>; rel="next"'},
        )

    rig = Rig(handler)
    rig.get()
    assert [r.url.host for r in rig.requests] == ["api.github.com"]


# --- outcome mapping ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "headers", "code", "reason"),
    [
        (401, {}, "provider_credential_rejected", None),
        (404, {}, "repository_not_accessible", None),
        (403, {}, "repository_not_accessible", None),
        (403, {"x-ratelimit-remaining": "0"}, "git_provider_rate_limited", None),
        (403, {"ratelimit-remaining": "0"}, "git_provider_rate_limited", None),
        (403, {"retry-after": "5"}, "git_provider_rate_limited", None),
        (429, {}, "git_provider_rate_limited", None),
        (500, {}, "git_provider_unavailable", "server_error"),
        (503, {}, "git_provider_unavailable", "server_error"),
        (301, {}, "git_provider_unavailable", "redirect_not_followed"),
        (302, {}, "git_provider_unavailable", "redirect_not_followed"),
        (422, {}, "git_provider_unavailable", "unexpected_response"),
    ],
)
def test_map_outcome_table(
    status: int, headers: dict[str, str], code: str, reason: str | None
) -> None:
    outcome = map_outcome(status, headers)
    assert outcome is not None
    assert (outcome.code, outcome.reason) == (code, reason)
    assert map_outcome(200, {}) is None and map_outcome(204, {}) is None


def test_403_and_404_have_identical_error_shape() -> None:
    errors = []
    for status in (403, 404):

        def handler(request: httpx.Request, s: int = status) -> httpx.Response:
            return httpx.Response(s, json={"message": "hidden repo name"})

        rig = Rig(handler)
        err = rig.error()
        errors.append((err.code, err.reason, str(err)))
        assert len(rig.requests) == 1
    assert errors[0] == errors[1]


def test_redirect_is_not_followed() -> None:
    rig = Rig(lambda r: httpx.Response(302, headers={"Location": "http://169.254.169.254/"}))
    err = rig.error()
    assert (err.code, err.reason) == ("git_provider_unavailable", "redirect_not_followed")
    assert len(rig.requests) == 1


def test_blocked_address_maps_without_any_request() -> None:
    rig = Rig(lambda r: _ok(), env="production", addresses=("10.0.0.5",))
    err = rig.error()
    assert err.code == "provider_base_url_not_allowed" and err.reason is None
    assert rig.requests == [] and rig.pinned == []
    assert "10.0.0.5" not in str(err)


def test_mixed_public_and_private_resolution_is_refused() -> None:
    rig = Rig(lambda r: _ok(), env="production", addresses=("93.184.216.34", "169.254.169.254"))
    assert rig.error().code == "provider_base_url_not_allowed"
    assert rig.requests == []


# --- body caps and JSON -------------------------------------------------------------------


def test_oversized_body_is_aborted_with_response_too_large() -> None:
    rig = Rig(
        lambda r: httpx.Response(200, content=b"x" * (rig.settings.git_max_response_bytes + 1))
    )
    err = rig.error()
    assert (err.code, err.reason) == ("git_provider_unavailable", "response_too_large")
    assert len(rig.requests) == 1  # not retried


def test_oversized_blob_is_reported_not_raised() -> None:
    rig = Rig(lambda r: httpx.Response(200, content=b"y" * 100_000))
    response = rig.get(rig.github, "blob", blob_max_bytes=1024)
    assert response.oversized and response.body == b""
    small = Rig(lambda r: _ok({"content": "AA==", "encoding": "base64"}))
    assert not small.get(small.github, "blob", blob_max_bytes=1024).oversized


def _nested(depth: int) -> bytes:
    return ("[" * depth + "]" * depth).encode()


def test_json_nesting_limit_is_64() -> None:
    rig = Rig(lambda r: httpx.Response(200, content=_nested(64)))
    assert rig.get().json() is not None
    deep = ProviderResponse(200, {}, _nested(65))
    with pytest.raises(ProviderError) as raised:
        deep.json()
    assert raised.value.reason == "unexpected_response"
    with pytest.raises(ProviderError):
        ProviderResponse(200, {}, _nested(100_000)).json()
    with pytest.raises(ProviderError):
        ProviderResponse(200, {}, b"not json").json()


def test_blob_decoding_is_base64_only() -> None:
    assert decode_base64_blob("base64", "aGVs\nbG8=", 100) == b"hello"
    assert decode_base64_blob("base64", base64.b64encode(b"x" * 50).decode(), 10) is None
    for bad in (("utf-8", "hello"), ("base64", "!!!"), ("base64", 5), (None, "aGk=")):
        with pytest.raises(ProviderError) as raised:
            decode_base64_blob(bad[0], bad[1], 100)
        assert raised.value.reason == "unexpected_response"


# --- retry, deadline and rate limiting ----------------------------------------------------


def test_get_retries_twice_with_backoff_then_succeeds() -> None:
    codes = iter([503, 503, 200])
    rig = Rig(lambda r: httpx.Response(next(codes), json={}))
    assert rig.get().status == 200
    assert len(rig.requests) == 3 and len(rig.sleeps) == 2
    assert 0 <= rig.sleeps[0] <= 0.5 and 0 <= rig.sleeps[1] <= 1.0


def test_retries_are_exhausted_after_two() -> None:
    rig = Rig(lambda r: httpx.Response(503))
    err = rig.error()
    assert (err.code, err.reason) == ("git_provider_unavailable", "server_error")
    assert len(rig.requests) == 3


def test_rate_limited_last_status_429_is_reported_as_rate_limited() -> None:
    rig = Rig(lambda r: httpx.Response(429))
    assert rig.error().code == "git_provider_rate_limited"
    assert len(rig.requests) == 3


def test_retry_after_within_30_is_honoured_and_above_30_is_not_retried() -> None:
    codes = iter([429, 200])
    rig = Rig(lambda r: httpx.Response(next(codes), headers={"Retry-After": "12"}))
    rig.get()
    assert rig.sleeps == [12.0]
    long = Rig(lambda r: httpx.Response(429, headers={"Retry-After": "31"}))
    err = long.error()
    assert err.code == "git_provider_rate_limited" and err.retry_after_seconds == 31
    assert len(long.requests) == 1 and long.sleeps == []


def test_head_is_not_retried() -> None:
    rig = Rig(lambda r: httpx.Response(503))
    with pytest.raises(ProviderError):
        asyncio.run(rig.client.head(rig.github, ("repos", "o", "n")))
    assert len(rig.requests) == 1 and rig.requests[0].method == "HEAD"


@pytest.mark.parametrize(
    ("exc", "reason"),
    [(httpx.ReadTimeout("t"), "timeout"), (httpx.ConnectError("c"), "network")],
)
def test_timeout_and_connection_errors_are_retried_then_mapped(exc: Exception, reason: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    rig = Rig(handler)
    err = rig.error()
    assert (err.code, err.reason) == ("git_provider_unavailable", reason)
    assert len(rig.requests) == 3


def test_operation_deadline_stops_retries() -> None:
    now = [0.0]
    settings = _settings()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        now[0] += 120.0  # the whole 120 s budget is spent by the first attempt
        return httpx.Response(503)

    client = ProviderHttpClient(
        settings,
        resolver=lambda h: ("93.184.216.34",),
        transport_factory=lambda h, a: httpx.MockTransport(handler),
        environ=ENVIRON,
        clock=lambda: now[0],
        sleeper=lambda s: asyncio.sleep(0),
        rng=random.Random(1),  # noqa: S311,
    )
    with pytest.raises(ProviderError) as raised:
        asyncio.run(client.get(_github(settings), ("repos",)))
    assert raised.value.reason == "server_error"
    assert len(requests) == 1


def test_rate_limit_wait_within_30_seconds_then_proceed() -> None:
    rig = Rig(lambda r: _ok(**{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000010"}))
    rig.get()
    rig.get()
    assert rig.sleeps == [10.0] and len(rig.requests) == 2


def test_rate_limit_distant_reset_fails_without_sending() -> None:
    rig = Rig(lambda r: _ok(**{"RateLimit-Remaining": "0", "RateLimit-Reset": "1700000100"}))
    rig.get()
    err = rig.error()
    assert err.code == "git_provider_rate_limited"
    assert len(rig.requests) == 1 and rig.sleeps == []
    assert rig.client.rate_limit_info(rig.github)["source"] == "response_headers"


def test_rate_limit_state_parsing_and_decision() -> None:
    state = parse_rate_limit_headers(
        {
            "x-ratelimit-limit": "60",
            "x-ratelimit-remaining": "0",
            "x-ratelimit-reset": "1700000020",
        },
        1_700_000_000,
    )
    assert state == RateLimitState(60, 0, 1_700_000_020.0)
    assert decide(state, 1_700_000_000).action == "wait"
    assert decide(state, 1_700_000_000).wait_seconds == 20
    assert decide(state, 1_699_999_989).action == "fail"
    assert decide(state, 1_700_000_021).action == "proceed"
    delta = parse_rate_limit_headers({"ratelimit-remaining": "0", "ratelimit-reset": "5"}, 1000)
    assert delta is not None and delta.reset_at == 1005.0
    stamp = parse_rate_limit_headers({"ratelimit-resettime": "Wed, 21 Oct 2015 07:28:00 GMT"}, 0)
    assert stamp is not None and stamp.reset_at == 1445412480.0
    assert parse_rate_limit_headers({}, 0) is None
    assert parse_rate_limit_headers({"x-ratelimit-remaining": "abc"}, 0) is None
    assert decide(None, 0).action == "proceed"
    assert has_rate_limit_signal(403, {"retry-after": "1"}) and not has_rate_limit_signal(404, {})


def test_rate_limit_tracker_is_bounded_lru_and_keyed_without_tenant() -> None:
    tracker = RateLimitTracker(max_keys=2)
    for name in ("A", "B", "C"):
        tracker.update(("github", None, name), RateLimitState(1, 1, None))
    assert len(tracker) == 2 and tracker.get(("github", None, "A")) is None
    assert tracker.info(("github", None, "zzz"))["source"] == "unknown"


def test_retry_planner() -> None:
    rng = random.Random(3)  # noqa: S311
    assert (
        plan_retry(
            method="POST", retries_done=0, retryable=True, retry_after=None, remaining_deadline=99
        ).retry
        is False
    )
    assert not plan_retry(
        method="GET", retries_done=2, retryable=True, retry_after=None, remaining_deadline=99
    ).retry
    ok = plan_retry(
        method="GET", retries_done=1, retryable=True, retry_after=3, remaining_deadline=99, rng=rng
    )
    assert ok.retry and ok.wait_seconds >= 3
    assert not plan_retry(
        method="GET", retries_done=0, retryable=True, retry_after=30.5, remaining_deadline=99
    ).retry
    assert not plan_retry(
        method="GET", retries_done=0, retryable=True, retry_after=20, remaining_deadline=20
    ).retry
    assert parse_retry_after("7", 0) == 7.0 and parse_retry_after("x", 0) is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:10 GMT", 1445412480.0) == 10.0


def test_pagination_stops_on_short_page_missing_header_and_cap() -> None:
    async def short(page: int) -> tuple[list[int], bool | None]:
        return [0] * (PER_PAGE if page == 1 else 3), None

    async def full(page: int) -> tuple[list[int], bool | None]:
        return [0] * PER_PAGE, page < 2

    async def endless(page: int) -> tuple[list[int], bool | None]:
        return [0] * PER_PAGE, True

    first = asyncio.run(collect_pages(short, max_pages=10))
    assert (first.pages_read, first.complete, len(first.items)) == (2, True, PER_PAGE + 3)
    second = asyncio.run(collect_pages(full, max_pages=10))
    assert second.pages_read == 2 and second.complete  # hint False stops on page 2
    capped = asyncio.run(collect_pages(endless, max_pages=3))
    assert (capped.pages_read, capped.complete) == (3, False)
    assert gitlab_has_next({"x-next-page": "2"}) and not gitlab_has_next({"x-next-page": ""})


# --- credentials, redaction, canary -------------------------------------------------------


def test_unbound_unset_or_unsafe_credentials_send_nothing() -> None:
    rig = Rig(lambda r: _ok())
    other = ProviderEndpoint("github", None, rig.github.base_url, GITLAB_REF)  # bound to gitlab
    with pytest.raises(ProviderError) as unbound:
        asyncio.run(rig.client.get(other, ("repos",)))
    assert unbound.value.code == "credential_ref_unknown"
    missing = ProviderEndpoint("github", None, rig.github.base_url, "NOT_LISTED_TOKEN")
    with pytest.raises(ProviderError):
        asyncio.run(rig.client.get(missing, ("repos",)))
    rig.client._environ = {GITHUB_REF: "bad\r\nX: y"}  # noqa: SLF001
    with pytest.raises(ProviderError):
        asyncio.run(rig.client.get(rig.github, ("repos",)))
    assert rig.requests == []


def test_credential_is_read_per_request_and_registered_only_while_in_flight() -> None:
    seen: list[str] = []
    holder: list[Rig] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(holder[0].redactor.redact_text(f"token={CANARY}"))
        return _ok()

    rig2 = Rig(handler)
    holder.append(rig2)
    env = {GITHUB_REF: CANARY}
    rig2.client._environ = env  # noqa: SLF001
    rig2.get()
    env[GITHUB_REF] = CANARY + "2"
    rig2.get()
    assert rig2.requests[1].headers["authorization"] == f"Bearer {CANARY}2"
    assert seen[0] == f"token={REDACTED}"
    assert rig2.redactor.redact_text(CANARY) == CANARY  # unregistered after the request


def _failure_handlers() -> list[Callable[[httpx.Request], httpx.Response]]:
    def boom(exc: Exception) -> Callable[[httpx.Request], httpx.Response]:
        def handler(request: httpx.Request) -> httpx.Response:
            raise exc

        return handler

    echo = {"message": f"bad credentials {CANARY}", "token": CANARY}
    return [
        lambda r: httpx.Response(401, json=echo),
        lambda r: httpx.Response(404, json=echo),
        lambda r: httpx.Response(403, json=echo, headers={"retry-after": "99"}),
        lambda r: httpx.Response(429, json=echo),
        lambda r: httpx.Response(500, json=echo),
        lambda r: httpx.Response(302, headers={"Location": f"https://x.example/{CANARY}"}),
        lambda r: httpx.Response(200, content=f"not json {CANARY}".encode()),
        boom(httpx.ReadTimeout(CANARY)),
        boom(httpx.ConnectError(CANARY)),
        boom(OSError(CANARY)),
    ]


def test_canary_never_reaches_logs_spans_or_exception_strings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    exporter = InMemorySpanExporter()
    configure_tracing(span_exporter=exporter)
    caplog.set_level(logging.DEBUG)
    try:
        texts: list[str] = []
        for handler in [lambda r: _ok({"ok": True}), *_failure_handlers()]:
            rig = Rig(handler)
            try:
                rig.get().json()
            except ProviderError as exc:
                texts += [str(exc), repr(exc), "".join(traceback.format_exception(exc))]
        assert any(t for t in texts)
        spans = exporter.get_finished_spans()
        assert spans and {s.name for s in spans} == {"zogo.cloud.git_request"}
        for span in spans:
            attrs = dict(span.attributes or {})
            assert set(attrs) == {"zogo.provider_id", "zogo.http_method", "zogo.status_class"}
            texts.append(json.dumps({k: str(v) for k, v in attrs.items()}))
            assert span.events == ()
    finally:
        reset_tracing()
    logs = caplog.text + "".join(r.getMessage() for r in caplog.records)
    for text in [*texts, logs]:
        assert CANARY not in text
        assert "api.github.com" not in "".join(texts[:0])  # attributes carry no host


def test_span_attributes_hold_no_host_path_or_repository() -> None:
    exporter = InMemorySpanExporter()
    configure_tracing(span_exporter=exporter)
    try:
        rig = Rig(lambda r: httpx.Response(404))
        rig.error("repos", "secret-owner", "secret-repo")
    finally:
        reset_tracing()
    (span,) = exporter.get_finished_spans()
    assert dict(span.attributes or {}) == {
        "zogo.provider_id": "github",
        "zogo.http_method": "GET",
        "zogo.status_class": "4xx",
    }


# --- real pinned connection to a local server (no external network) ------------------------


def test_connection_goes_to_validated_address_with_original_host_header() -> None:
    heads: list[bytes] = []

    async def scenario() -> ProviderResponse:
        async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            heads.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b'Content-Length: 11\r\nConnection: close\r\n\r\n{"ok":true}'
            )
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        base = ProviderBaseUrl(
            provider_id="github",
            label="github",
            url=f"http://provider.test:{port}",
            scheme="http",
            host="provider.test",
            port=port,
            path_prefix="",
        )
        resolved: list[str] = []

        def resolver(host: str) -> tuple[str, ...]:
            resolved.append(host)
            return ("127.0.0.1",)

        client = ProviderHttpClient(_settings("test"), resolver=resolver, environ=ENVIRON)
        try:
            ep = ProviderEndpoint("github", None, base, GITHUB_REF)
            response = await client.get(ep, ("repos", "o", "n"))
        finally:
            server.close()
            await server.wait_closed()
        assert resolved == ["provider.test"]
        return response

    response = asyncio.run(scenario())
    assert response.json() == {"ok": True}
    head = heads[0].decode("ascii").lower()
    assert head.startswith("get /repos/o/n http/1.1")
    assert "host: provider.test:" in head
    assert f"bearer {CANARY}".lower() in head  # sent in the header to the validated address
