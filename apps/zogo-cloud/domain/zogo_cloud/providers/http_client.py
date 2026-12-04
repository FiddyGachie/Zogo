"""Provider_Http_Client: the one hardened read path to live Git providers (Requirement 24.8-24.14).

* ``GET`` and ``HEAD`` only, checked before any network activity.
* No redirects, no proxy environment, TLS verified against the system trust store.
* The host is resolved once, every address is checked by the address guard, and the connection is
  made to a validated address while the URL host (and so ``Host`` and TLS SNI) stays the original.
* Four timeouts, an operation deadline, a streamed body with a byte cap, JSON nesting limit 64.
* URLs come only from the base URL, a fixed template and percent-encoded segments.
* The credential is read from its named environment variable for each request, is sent only in a
  header, is registered with the Redactor while the request runs, and appears in no log record,
  span, metric or exception string. Provider message text is never copied.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import random
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal
from urllib.parse import quote

import httpcore
import httpx
from opentelemetry import metrics
from zogo_observability.redaction import Redactor
from zogo_observability.tracing import get_tracer

from zogo_cloud.providers.address_guard import (
    AddressBlockedError,
    AddressResolutionError,
    Resolver,
    resolve_validated,
    system_resolver,
)
from zogo_cloud.providers.base_urls import ProviderBaseUrl
from zogo_cloud.providers.rate_limit import (
    RateLimitKey,
    RateLimitTracker,
    has_rate_limit_signal,
    parse_rate_limit_headers,
)
from zogo_cloud.providers.retry import parse_retry_after, plan_retry
from zogo_cloud.settings import CloudSettings

logger = logging.getLogger(__name__)

ALLOWED_METHODS: Final = frozenset({"GET", "HEAD"})
GITHUB_API_VERSION: Final = "2022-11-28"
MAX_JSON_DEPTH: Final = 64
_BLOB_OVERHEAD_BYTES: Final = 4096

CODE_CREDENTIAL_REJECTED: Final = "provider_credential_rejected"
CODE_NOT_ACCESSIBLE: Final = "repository_not_accessible"
CODE_RATE_LIMITED: Final = "git_provider_rate_limited"
CODE_UNAVAILABLE: Final = "git_provider_unavailable"
CODE_BASE_URL_NOT_ALLOWED: Final = "provider_base_url_not_allowed"
CODE_CREDENTIAL_REF_UNKNOWN: Final = "credential_ref_unknown"

Reason = Literal[
    "server_error",
    "timeout",
    "network",
    "redirect_not_followed",
    "response_too_large",
    "unexpected_response",
]

_meter = metrics.get_meter("zogo")
_git_requests = _meter.create_counter(
    "zogo_cloud_git_requests_total", description="Provider requests by status class."
)
_rate_limit_waits = _meter.create_counter(
    "zogo_cloud_git_rate_limit_waits_total", description="Waits for a provider rate-limit reset."
)

Sleeper = Callable[[float], Awaitable[None]]


class ProviderError(Exception):
    """A mapped provider outcome. The message is built from fixed words, never provider text."""

    def __init__(
        self,
        code: str,
        reason: str | None = None,
        *,
        retry_after_seconds: int | None = None,
        http_status: int | None = None,
    ) -> None:
        super().__init__(f"{code}:{reason}" if reason else code)
        self.code = code
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds
        self.http_status = http_status


@dataclass(frozen=True)
class Outcome:
    code: str
    reason: Reason | None
    retryable: bool


# R24.9 as a table: (predicate on status and rate-limit signal) -> outcome, first match wins.
_OUTCOME_TABLE: Final[tuple[tuple[Callable[[int, bool], bool], Outcome], ...]] = (
    (lambda s, rl: rl, Outcome(CODE_RATE_LIMITED, None, True)),
    (lambda s, rl: s == 401, Outcome(CODE_CREDENTIAL_REJECTED, None, False)),
    (lambda s, rl: s in (403, 404), Outcome(CODE_NOT_ACCESSIBLE, None, False)),
    (lambda s, rl: 300 <= s < 400, Outcome(CODE_UNAVAILABLE, "redirect_not_followed", False)),
    (lambda s, rl: s >= 500, Outcome(CODE_UNAVAILABLE, "server_error", True)),
    (lambda s, rl: True, Outcome(CODE_UNAVAILABLE, "unexpected_response", False)),
)


def map_outcome(status: int, headers: Mapping[str, str]) -> Outcome | None:
    """The only place where an HTTP status becomes a code. ``None`` means success (2xx)."""
    if 200 <= status < 300:
        return None
    signal = has_rate_limit_signal(status, headers)
    for predicate, outcome in _OUTCOME_TABLE:
        if predicate(status, signal):
            return outcome
    raise AssertionError("unreachable")  # pragma: no cover


class OperationDeadline:
    """One adapter method's time budget, shared by its pages and retries."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())


@dataclass(frozen=True)
class ProviderEndpoint:
    """Everything the Request_Context resolved from the stored connection; no URL, no token."""

    provider_id: Literal["github", "gitlab"]
    provider_instance: str | None
    base_url: ProviderBaseUrl
    credential_ref: str

    @property
    def rate_limit_key(self) -> RateLimitKey:
        return (self.provider_id, self.provider_instance, self.credential_ref)


def _json_depth_exceeds(value: object, limit: int) -> bool:
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            children: Sequence[object] = list(item.values())
        elif isinstance(item, list):
            children = item
        else:
            continue
        if depth > limit:
            return True
        stack.extend((child, depth + 1) for child in children)
    return False


@dataclass(frozen=True)
class ProviderResponse:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes
    oversized: bool = False
    """True only for a blob read that exceeded the blob cap (body is empty)."""

    def json(self) -> Any:
        """Parse the body with a nesting limit of 64; any failure is ``unexpected_response``."""
        try:
            value = json.loads(self.body)
        except (ValueError, RecursionError):
            raise ProviderError(CODE_UNAVAILABLE, "unexpected_response") from None
        if _json_depth_exceeds(value, MAX_JSON_DEPTH):
            raise ProviderError(CODE_UNAVAILABLE, "unexpected_response")
        return value


def decode_base64_blob(encoding: object, content: object, max_bytes: int) -> bytes | None:
    """Decode a provider blob. Only ``base64`` is accepted (R24.13).

    Returns ``None`` when the decoded size exceeds ``max_bytes`` (a ``too_large`` skip).
    """
    if encoding != "base64" or not isinstance(content, str):
        raise ProviderError(CODE_UNAVAILABLE, "unexpected_response")
    compact = "".join(content.split())
    if (len(compact) // 4) * 3 > max_bytes + 3:
        return None
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        raise ProviderError(CODE_UNAVAILABLE, "unexpected_response") from None
    return None if len(data) > max_bytes else data


def build_url(
    base: ProviderBaseUrl,
    segments: Sequence[str],
    query: Mapping[str, str] | None = None,
) -> str:
    """Base URL + fixed template + percent-encoded segments (``/`` becomes ``%2F``)."""
    path = base.path_prefix
    for segment in segments:
        if segment in {"", ".", ".."}:
            raise ValueError("invalid path segment")
        path += "/" + quote(segment, safe="")
    port = f":{base.port}" if base.port is not None else ""
    url = f"{base.scheme}://{base.host}{port}{path}"
    if query:
        url += "?" + "&".join(
            f"{quote(key, safe='')}={quote(value, safe='')}" for key, value in query.items()
        )
    return url


# --------------------------------------------------------------------------------------------
# Transport that connects to a validated address and keeps the original host for Host and SNI.
# --------------------------------------------------------------------------------------------


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, addresses: Sequence[str]) -> None:
        self._addresses = tuple(addresses)
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        last: Exception | None = None
        for address in self._addresses:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout, OSError) as exc:
                last = exc
        if last is None:
            raise httpcore.ConnectError("no address")
        raise last

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Any = None
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("unix sockets are not supported")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PoolStream(httpx.AsyncByteStream):
    def __init__(self, stream: AsyncIterator[bytes], close: Callable[[], Awaitable[None]]) -> None:
        self._stream = stream
        self._close = close

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._stream:
                yield chunk
        except httpcore.TimeoutException:
            raise httpx.ReadTimeout("timeout") from None
        except (httpcore.NetworkError, httpcore.ProtocolError):
            raise httpx.ReadError("network") from None

    async def aclose(self) -> None:
        await self._close()


class PinnedTransport(httpx.AsyncBaseTransport):
    """One connection pool per request, pinned to validated addresses, system trust store."""

    def __init__(self, addresses: Sequence[str]) -> None:
        context = ssl.create_default_context()
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=context,
            max_connections=1,
            max_keepalive_connections=0,
            http1=True,
            http2=False,
            network_backend=_PinnedBackend(addresses),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=url.raw_scheme,
                host=url.raw_host,
                port=url.port,
                target=url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        try:
            response = await self._pool.handle_async_request(core_request)
        except httpcore.TimeoutException:
            raise httpx.TimeoutException("timeout") from None
        except (
            httpcore.NetworkError,
            httpcore.ProtocolError,
            httpcore.ProxyError,
            httpcore.UnsupportedProtocol,
        ):
            raise httpx.TransportError("network") from None
        core_stream: Any = response.stream
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_PoolStream(core_stream.__aiter__(), core_stream.aclose),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


TransportFactory = Callable[[str, Sequence[str]], httpx.AsyncBaseTransport]
"""``(host, validated_addresses) -> transport``; tests inject a stub here."""


def _default_transport(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
    return PinnedTransport(addresses)


# --------------------------------------------------------------------------------------------
# Client
# --------------------------------------------------------------------------------------------


def _status_class(status: int | None) -> str:
    if status is None or not 200 <= status < 600:
        return "error"
    return f"{status // 100}xx"


class ProviderHttpClient:
    def __init__(
        self,
        settings: CloudSettings,
        *,
        resolver: Resolver = system_resolver,
        transport_factory: TransportFactory | None = None,
        redactor: Redactor | None = None,
        environ: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        sleeper: Sleeper = asyncio.sleep,
        rng: random.Random | None = None,
        rate_limits: RateLimitTracker | None = None,
        version: str = "0.0.0",
    ) -> None:
        self._settings = settings
        self._resolver = resolver
        self._transport_factory = transport_factory or _default_transport
        self._redactor = redactor or Redactor()
        self._environ = environ
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleeper = sleeper
        self._rng = rng
        self.rate_limits = rate_limits or RateLimitTracker()
        self._user_agent = f"zogo-cloud/{version}"

    # -- public API ------------------------------------------------------------------------

    def new_deadline(self) -> OperationDeadline:
        return OperationDeadline(self._settings.git_operation_deadline_seconds, self._clock)

    def rate_limit_info(self, ep: ProviderEndpoint) -> dict[str, object]:
        return self.rate_limits.info(ep.rate_limit_key)

    async def get(
        self,
        ep: ProviderEndpoint,
        path_segments: Sequence[str],
        *,
        query: Mapping[str, str] | None = None,
        blob_max_bytes: int | None = None,
        deadline: OperationDeadline | None = None,
    ) -> ProviderResponse:
        """``blob_max_bytes`` marks a file-blob read: the cap is the encoded size of that many
        bytes and an overrun returns ``oversized=True`` instead of raising."""
        return await self.request(
            "GET",
            ep,
            path_segments,
            query=query,
            blob_max_bytes=blob_max_bytes,
            deadline=deadline,
        )

    async def head(
        self,
        ep: ProviderEndpoint,
        path_segments: Sequence[str],
        *,
        deadline: OperationDeadline | None = None,
    ) -> ProviderResponse:
        return await self.request("HEAD", ep, path_segments, deadline=deadline)

    async def request(
        self,
        method: str,
        ep: ProviderEndpoint,
        path_segments: Sequence[str],
        *,
        query: Mapping[str, str] | None = None,
        blob_max_bytes: int | None = None,
        deadline: OperationDeadline | None = None,
    ) -> ProviderResponse:
        if method not in ALLOWED_METHODS:
            raise ValueError("method not allowed")
        url = build_url(ep.base_url, path_segments, query)
        deadline = deadline or self.new_deadline()
        retries_done = 0
        while True:
            await self._await_rate_limit(ep)
            try:
                return await self._attempt(method, ep, url, blob_max_bytes, deadline)
            except _Retryable as failure:
                decision = plan_retry(
                    method=method,
                    retries_done=retries_done,
                    retryable=True,
                    retry_after=failure.retry_after,
                    remaining_deadline=deadline.remaining(),
                    rng=self._rng,
                )
                if not decision.retry:
                    raise failure.error from None
                retries_done += 1
                await self._sleeper(decision.wait_seconds)

    # -- internals -------------------------------------------------------------------------

    async def _await_rate_limit(self, ep: ProviderEndpoint) -> None:
        decision = self.rate_limits.decide(ep.rate_limit_key, self._wall_clock())
        if decision.action == "fail":
            raise ProviderError(CODE_RATE_LIMITED)
        if decision.action == "wait":
            _rate_limit_waits.add(1, {"provider_id": ep.provider_id})
            await self._sleeper(decision.wait_seconds)

    def _credential(self, ep: ProviderEndpoint) -> str:
        if not self._settings.is_credential_bound(
            ep.credential_ref, ep.provider_id, ep.provider_instance
        ):
            raise ProviderError(CODE_CREDENTIAL_REF_UNKNOWN)
        env = os.environ if self._environ is None else self._environ
        value = env.get(ep.credential_ref, "")
        if not value or any(ch in value for ch in "\r\n\x00"):
            raise ProviderError(CODE_CREDENTIAL_REF_UNKNOWN)
        return value

    def _headers(self, ep: ProviderEndpoint, credential: str) -> dict[str, str]:
        headers = {
            "User-Agent": self._user_agent,
            "Accept-Encoding": "identity",
        }
        if ep.provider_id == "github":
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = GITHUB_API_VERSION
            headers["Authorization"] = f"Bearer {credential}"
        else:
            headers["Accept"] = "application/json"
            headers["PRIVATE-TOKEN"] = credential
        return headers

    async def _attempt(
        self,
        method: str,
        ep: ProviderEndpoint,
        url: str,
        blob_max_bytes: int | None,
        deadline: OperationDeadline,
    ) -> ProviderResponse:
        credential = self._credential(ep)
        status: int | None = None
        span_cm = get_tracer().start_as_current_span(
            "zogo.cloud.git_request", record_exception=False, set_status_on_exception=False
        )
        with span_cm as span:
            span.set_attribute("zogo.provider_id", ep.provider_id)
            span.set_attribute("zogo.http_method", method)
            try:
                with self._redactor.scoped_secret(credential):
                    response = await self._send(
                        method, ep, url, credential, blob_max_bytes, deadline
                    )
                status = response.status
                return response
            except _Retryable as failure:
                status = failure.error.http_status
                raise
            except ProviderError as error:
                status = error.http_status
                raise
            finally:
                status_class = _status_class(status)
                span.set_attribute("zogo.status_class", status_class)
                _git_requests.add(1, {"status_class": status_class})

    async def _send(
        self,
        method: str,
        ep: ProviderEndpoint,
        url: str,
        credential: str,
        blob_max_bytes: int | None,
        deadline: OperationDeadline,
    ) -> ProviderResponse:
        remaining = deadline.remaining()
        if remaining <= 0:
            raise ProviderError(CODE_UNAVAILABLE, "timeout")
        try:
            addresses = await asyncio.to_thread(
                resolve_validated, ep.base_url.host, self._settings.env, self._resolver
            )
        except AddressBlockedError:
            raise ProviderError(CODE_BASE_URL_NOT_ALLOWED) from None
        except AddressResolutionError:
            raise _Retryable(ProviderError(CODE_UNAVAILABLE, "network")) from None

        per_request = float(self._settings.git_timeout_seconds)
        timeout = httpx.Timeout(
            connect=per_request, read=per_request, write=per_request, pool=per_request
        )
        cap = (
            self._settings.git_max_response_bytes
            if blob_max_bytes is None
            else (blob_max_bytes // 3 + 1) * 4 + _BLOB_OVERHEAD_BYTES
        )
        transport = self._transport_factory(ep.base_url.host, addresses)
        try:
            async with asyncio.timeout(remaining):
                async with httpx.AsyncClient(
                    transport=transport,
                    follow_redirects=False,
                    trust_env=False,
                    timeout=timeout,
                ) as client:
                    request = client.build_request(
                        method, url, headers=self._headers(ep, credential)
                    )
                    response = await client.send(request, stream=True)
                    try:
                        return await self._read(
                            response, ep, cap, blob_max_bytes is not None, method
                        )
                    finally:
                        await response.aclose()
        except (TimeoutError, httpx.TimeoutException):
            raise _Retryable(ProviderError(CODE_UNAVAILABLE, "timeout")) from None
        except (httpx.HTTPError, OSError, ssl.SSLError, httpx.InvalidURL):
            raise _Retryable(ProviderError(CODE_UNAVAILABLE, "network")) from None

    async def _read(
        self,
        response: httpx.Response,
        ep: ProviderEndpoint,
        cap: int,
        is_blob: bool,
        method: str,
    ) -> ProviderResponse:
        headers = {name.lower(): value for name, value in response.headers.items()}
        status = response.status_code
        now = self._wall_clock()
        self.rate_limits.update(ep.rate_limit_key, parse_rate_limit_headers(headers, now))
        outcome = map_outcome(status, headers)
        if outcome is not None:
            retry_after = parse_retry_after(headers.get("retry-after"), now)
            hint = None if retry_after is None else int(retry_after + 0.999)
            error = ProviderError(
                outcome.code, outcome.reason, retry_after_seconds=hint, http_status=status
            )
            if outcome.retryable:
                raise _Retryable(error, retry_after)
            raise error
        if method == "HEAD":
            return ProviderResponse(status, headers, b"")
        declared = headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and int(declared) > cap:
            return self._too_large(status, headers, is_blob)
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > cap:
                return self._too_large(status, headers, is_blob)
            chunks.append(chunk)
        return ProviderResponse(status, headers, b"".join(chunks))

    @staticmethod
    def _too_large(status: int, headers: Mapping[str, str], is_blob: bool) -> ProviderResponse:
        if is_blob:
            return ProviderResponse(status, headers, b"", oversized=True)
        raise ProviderError(CODE_UNAVAILABLE, "response_too_large")


class _Retryable(Exception):
    """Internal: a failure the retry planner may retry. Carries the mapped error only."""

    def __init__(self, error: ProviderError, retry_after: float | None = None) -> None:
        super().__init__(str(error))
        self.error = error
        self.retry_after = retry_after
