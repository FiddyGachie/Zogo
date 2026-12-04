"""Transport and SSRF tests (task 28.3; Requirements 24.8-24.16, 27.3, 27.4, 27.9).

Extends ``test_cloud_address_guard.py``, ``test_cloud_http_client.py`` and
``test_cloud_provider_settings.py`` with the exhaustive range table, the rebinding double, the
redirect/size/nesting/retry/rate-limit transport cases, the canary sweep across every R24.9
outcome and the tenant-isolation counting transport. No test opens a network connection: stub
transports are injected, and ``httpcore``'s TCP connect is replaced where the real pinned
transport is exercised.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import logging
import random
import ssl
import traceback
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID, uuid4

import httpcore
import httpx
import pytest
from cloud_provider_stub import StubProvider  # type: ignore[import-not-found]
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppRegistry
from platform_core.registry.loader import AppLoadResult
from platform_core.tenant_resolution import Membership
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings
from zogo_cloud.manifest import get_app_definition
from zogo_cloud.providers import http_client
from zogo_cloud.providers.address_guard import (
    AddressBlockedError,
    AddressResolutionError,
    classify,
    validate_addresses,
)
from zogo_cloud.providers.base_urls import (
    build_github_base_url,
    build_gitlab_base_urls,
    lookup_base_url,
    provider_base_url_blocked_event,
)
from zogo_cloud.providers.http_client import (
    ALLOWED_METHODS,
    MAX_JSON_DEPTH,
    PinnedTransport,
    ProviderEndpoint,
    ProviderError,
    ProviderHttpClient,
    ProviderResponse,
)
from zogo_cloud.settings import CloudSettings, CloudSettingsError, load_cloud_settings
from zogo_cloud.store import CloudStore, FindingRecord
from zogo_observability.redaction import Redactor
from zogo_observability.tracing import configure_tracing, reset_tracing

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")
CANARY = "canary-token-0123456789abcdef"
GH_REF = "GH_CANARY_TOKEN"
GL_REF = "GL_CANARY_TOKEN"
CORP_REF = "CORP_CANARY_TOKEN"
ENVIRON = {GH_REF: CANARY, GL_REF: CANARY + "-gl", CORP_REF: CANARY + "-corp"}
PUBLIC = "93.184.216.34"
ENVS = ("local", "test", "staging", "production")
STRICT_ENVS = ("staging", "production")

# --- 1. Address-range table ---------------------------------------------------------------

ALWAYS_RANGES = (
    "0.0.0.0/8",
    "169.254.0.0/16",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "::/128",
    "fe80::/10",
    "ff00::/8",
)
STRICT_RANGES = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "::1/128",
    "fc00::/7",
    "2001:db8::/32",
)
Network = ipaddress.IPv4Network | ipaddress.IPv6Network
IP = ipaddress.IPv4Address | ipaddress.IPv6Address


def _oracle(ip: IP, env: str) -> str | None:
    """Independent expectation built from the requirement text, not from the module."""
    names = ALWAYS_RANGES + (STRICT_RANGES if env in STRICT_ENVS else ())
    for name in names:
        network = ipaddress.ip_network(name)
        if ip.version == network.version and ip in network:
            return name
    return None


def _points(name: str) -> list[tuple[str, IP]]:
    network = ipaddress.ip_network(name)
    first = network.network_address
    last = network.broadcast_address
    version = network.version
    top = (1 << (32 if version == 4 else 128)) - 1
    make = ipaddress.IPv4Address if version == 4 else ipaddress.IPv6Address
    points: list[tuple[str, IP]] = [
        ("first", first),
        ("interior", make(int(first) + network.num_addresses // 2)),
        ("last", last),
    ]
    if int(first) > 0:
        points.append(("before", make(int(first) - 1)))
    if int(last) < top:
        points.append(("after", make(int(last) + 1)))
    return points


RANGE_CASES = [
    pytest.param(name, label, str(ip), id=f"{name}-{label}")
    for name in ALWAYS_RANGES + STRICT_RANGES
    for label, ip in _points(name)
]


@pytest.mark.parametrize("env", ENVS)
@pytest.mark.parametrize(("name", "label", "text"), RANGE_CASES)
def test_every_range_first_last_interior_and_neighbours_in_each_environment(
    name: str, label: str, text: str, env: str
) -> None:
    ip = ipaddress.ip_address(text)
    expected = _oracle(ip, env)
    assert classify(ip, env) == expected
    if label in ("first", "interior", "last"):
        in_force = name in ALWAYS_RANGES or env in STRICT_ENVS
        assert (expected == name) is in_force
        assert (expected is None) is (not in_force)


def test_local_and_test_allow_loopback_and_private_and_staging_production_do_not() -> None:
    for text in ("127.0.0.1", "10.0.0.1", "192.168.0.1", "::1", "fd00::1"):
        ip = ipaddress.ip_address(text)
        assert classify(ip, "local") is None and classify(ip, "test") is None
        assert classify(ip, "staging") and classify(ip, "production")


def _embeddings(v4: ipaddress.IPv4Address) -> list[tuple[str, ipaddress.IPv6Address]]:
    value = int(v4)
    return [
        ("mapped", ipaddress.IPv6Address((0xFFFF << 32) | value)),
        ("nat64", ipaddress.IPv6Address(int(ipaddress.IPv6Address("64:ff9b::")) | value)),
        ("6to4", ipaddress.IPv6Address((0x2002 << 112) | (value << 80))),
    ]


EMBEDDED_CASES = [
    pytest.param(str(ip), id=f"{name}-{label}")
    for name in ALWAYS_RANGES[:4] + STRICT_RANGES[:10]
    for label, ip in _points(name)
    if isinstance(ip, ipaddress.IPv4Address)
]


@pytest.mark.parametrize("env", ENVS)
@pytest.mark.parametrize("text", EMBEDDED_CASES)
def test_embedded_ipv4_matches_the_plain_ipv4_classification(text: str, env: str) -> None:
    v4 = ipaddress.IPv4Address(text)
    expected = _oracle(v4, env)
    for kind, v6 in _embeddings(v4):
        assert classify(v6, env) == expected, kind


def test_ipv6_that_only_resembles_an_embedding_is_classified_as_ipv6() -> None:
    # Outside ::ffff:0:0/96, 64:ff9b::/96 and 2002::/16, so the IPv6 ranges decide.
    for text in ("::127.0.0.1", "64:ff9c::7f00:1", "2003:7f00:1::", "::ffff:0:7f00:1"):
        assert classify(ipaddress.ip_address(text), "production") is None, text
    assert classify(ipaddress.ip_address("fe80::7f00:1"), "production") == "fe80::/10"


@pytest.mark.parametrize("env", ENVS)
@pytest.mark.parametrize("name", ALWAYS_RANGES + STRICT_RANGES)
def test_host_with_one_public_and_one_blocked_address_is_refused_in_either_order(
    name: str, env: str
) -> None:
    blocked = str(ipaddress.ip_network(name).network_address)
    public = "2606:4700::1"
    in_force = name in ALWAYS_RANGES or env in STRICT_ENVS
    for order in ((PUBLIC, blocked, public), (blocked, PUBLIC), (public, PUBLIC, blocked)):
        if in_force:
            with pytest.raises(AddressBlockedError) as raised:
                validate_addresses(order, env)
            assert raised.value.range_name == _oracle(ipaddress.ip_address(blocked), env)
            assert blocked not in str(raised.value)
        else:
            assert validate_addresses(order, env) == order


@pytest.mark.parametrize(
    "answer",
    [("not-an-ip",), ("1.2.3",), ("",), ("999.1.1.1",), (PUBLIC, "not-an-ip"), ("0x7f.1",)],
)
def test_unparseable_resolver_output_fails_closed(answer: tuple[str, ...]) -> None:
    with pytest.raises(AddressResolutionError):
        validate_addresses(answer, "production")


def test_zone_id_does_not_hide_a_blocked_address() -> None:
    with pytest.raises(AddressBlockedError):
        validate_addresses(("fe80::1%eth0",), "local")


# --- 2. Rebinding double and pinned connection --------------------------------------------


class RebindingResolver:
    """Public on the first resolution, loopback on every later one."""

    def __init__(self, first: Sequence[str] = (PUBLIC,), later: Sequence[str] = ("127.0.0.1",)):
        self.first, self.later = tuple(first), tuple(later)
        self.calls: list[str] = []

    def __call__(self, host: str) -> Sequence[str]:
        self.calls.append(host)
        return self.first if len(self.calls) == 1 else self.later


class Connections:
    """Replaces the TCP connect of ``httpcore`` so nothing leaves the process."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.targets: list[tuple[str, int]] = []
        record = self.targets

        async def connect_tcp(
            self: object,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: object = None,
        ) -> httpcore.AsyncNetworkStream:
            record.append((host, port))
            raise httpcore.ConnectError("refused")

        monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect_tcp)


def _settings(env: str = "test", **updates: str) -> CloudSettings:
    return load_cloud_settings(
        {
            "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY,
            "ZOGO_ENV": env,
            "ZOGO_CLOUD_GITLAB_BASE_URLS": "corp=https://git.corp.example.com/gl",
            "ZOGO_CLOUD_CREDENTIAL_REFS": f"{GH_REF},{GL_REF}=gitlab/gitlab-com,"
            f"{CORP_REF}=gitlab/corp",
            **updates,
        }
    )


def _github(settings: CloudSettings, ref: str = GH_REF) -> ProviderEndpoint:
    return ProviderEndpoint("github", None, build_github_base_url(settings), ref)


def _gitlab(settings: CloudSettings, label: str, ref: str) -> ProviderEndpoint:
    return ProviderEndpoint("gitlab", label, build_gitlab_base_urls(settings)[label], ref)


class MaxRng(random.Random):
    """Jitter at its upper bound, so the retry schedule is exact."""

    def uniform(self, a: float, b: float) -> float:
        return b


def _no_sleep() -> tuple[list[float], Callable[[float], Any]]:
    sleeps: list[float] = []

    async def sleeper(seconds: float) -> None:
        sleeps.append(seconds)

    return sleeps, sleeper


def test_rebinding_double_never_connects_to_the_second_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R27.4. Attempt 1 resolves public and connects only there. Attempt 2 resolves to loopback,
    which production blocks, so no connection is made to 127.0.0.1."""
    connections = Connections(monkeypatch)
    resolver = RebindingResolver()
    settings = _settings("production")
    _, sleeper = _no_sleep()
    client = ProviderHttpClient(
        settings, resolver=resolver, environ=ENVIRON, sleeper=sleeper, rng=MaxRng()
    )
    with pytest.raises(ProviderError) as raised:
        asyncio.run(client.get(_github(settings), ("repos", "o", "n")))
    assert raised.value.code == "provider_base_url_not_allowed"
    assert connections.targets == [(PUBLIC, 443)]
    assert resolver.calls == ["api.github.com", "api.github.com"]  # one lookup per attempt
    assert "127.0.0.1" not in str(raised.value) and "api.github.com" not in str(raised.value)


def test_rebinding_double_in_local_environment_still_pins_each_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loopback is allowed in ``test``, so each attempt connects to what it validated and the
    transport itself never resolves again (the host name is never passed to connect)."""
    connections = Connections(monkeypatch)
    resolver = RebindingResolver(first=(PUBLIC, "2606:4700::1"), later=(PUBLIC,))
    settings = _settings("test")
    _, sleeper = _no_sleep()
    client = ProviderHttpClient(
        settings, resolver=resolver, environ=ENVIRON, sleeper=sleeper, rng=MaxRng()
    )
    with pytest.raises(ProviderError) as raised:
        asyncio.run(client.get(_github(settings), ("repos", "o", "n")))
    assert (raised.value.code, raised.value.reason) == ("git_provider_unavailable", "network")
    assert len(resolver.calls) == 3  # attempts, never inside the connection path
    assert connections.targets == [
        (PUBLIC, 443),
        ("2606:4700::1", 443),  # first attempt walks its validated list
        (PUBLIC, 443),
        (PUBLIC, 443),
    ]
    assert all(host != "api.github.com" for host, _ in connections.targets)


def test_stub_transport_receives_only_the_validated_addresses() -> None:
    seen: list[tuple[str, tuple[str, ...]]] = []
    resolver = RebindingResolver(first=(PUBLIC,), later=("127.0.0.1",))
    settings = _settings("production")

    def factory(host: str, addresses: Sequence[str]) -> httpx.AsyncBaseTransport:
        seen.append((host, tuple(addresses)))
        return httpx.MockTransport(lambda request: httpx.Response(200, json={}))

    client = ProviderHttpClient(
        settings, resolver=resolver, transport_factory=factory, environ=ENVIRON
    )
    asyncio.run(client.get(_github(settings), ("repos",)))
    assert seen == [("api.github.com", (PUBLIC,))] and len(resolver.calls) == 1


def test_proxy_environment_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "HTTP_PROXY"):
        monkeypatch.setenv(name, "http://proxy.invalid:3128")
    connections = Connections(monkeypatch)
    settings = _settings("test")
    _, sleeper = _no_sleep()
    client = ProviderHttpClient(
        settings, resolver=lambda host: (PUBLIC,), environ=ENVIRON, sleeper=sleeper
    )
    with pytest.raises(ProviderError):
        asyncio.run(client.get(_github(settings), ("repos",)))
    assert {target for target in connections.targets} == {(PUBLIC, 443)}


def test_tls_verification_uses_the_system_trust_store_and_cannot_be_disabled() -> None:
    transport = PinnedTransport([PUBLIC])
    context = cast(ssl.SSLContext, transport._pool._ssl_context)  # noqa: SLF001
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname is True
    assert not any(
        name in ProviderHttpClient.__init__.__code__.co_varnames
        for name in ("verify", "ssl_context", "cafile", "insecure")
    )


# --- 3. API: base_url in a request body, labels outside the allowlist -----------------------

TENANT = uuid4()


class _Auth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class _Directory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        return [Membership(TENANT, str(TENANT), Role.OWNER)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["cloud"]


def _api(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ZOGO_ENV", "test")
    monkeypatch.setenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", KEY)
    monkeypatch.setenv("ZOGO_CLOUD_GITLAB_BASE_URLS", "corp=https://git.corp.example.com/gl")
    monkeypatch.setenv("ZOGO_CLOUD_CREDENTIAL_REFS", f"{GH_REF},{CORP_REF}=gitlab/corp")
    monkeypatch.setenv(GH_REF, CANARY)
    monkeypatch.setenv(CORP_REF, CANARY + "-corp")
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
        store.settings, credential_refs=(GH_REF, CORP_REF)
    ).factory
    return TestClient(app)


HEADERS = {"Authorization": "Bearer owner", "X-Zogo-App": "cloud"}
EVIL = "https://attacker.example.net/evil-path"


def _repo_body(**updates: object) -> dict[str, object]:
    body: dict[str, object] = {
        "provider_id": "github",
        "full_name": "octo/repo",
        "credential_ref": GH_REF,
        "read_only_attestation": True,
    }
    body.update(updates)
    return body


def _connect(client: TestClient, body: dict[str, object]) -> Any:
    return client.post(f"{API_PREFIX}/cloud/repositories", json=body, headers=HEADERS)


@pytest.mark.parametrize(
    "extra",
    [
        {"base_url": EVIL},
        {"BASE_URL": EVIL},
        {"baseUrl": EVIL},
        {"provider_base_url": EVIL},
        {"api_base_url": EVIL},
        {"url": EVIL, "host": "attacker.example.net"},
        {"proxy": EVIL},
        {"extra": {"base_url": EVIL}},
    ],
)
def test_request_bodies_naming_a_base_url_are_rejected_and_never_echoed(
    monkeypatch: pytest.MonkeyPatch, extra: dict[str, object]
) -> None:
    client = _api(monkeypatch)
    created = _connect(client, _repo_body(provider_id="github", **extra))
    assert created.status_code == 422 and created.json()["error"]["code"] == "validation_error"
    assert "attacker" not in created.text and EVIL not in created.text
    ok = _connect(client, _repo_body())
    assert ok.status_code == 201, ok.text
    repo_id = ok.json()["repository_id"]
    for method, path, body in (
        ("patch", f"/cloud/repositories/{repo_id}", {"criticality": "high", **extra}),
        ("post", f"/cloud/repositories/{repo_id}/assessments", {"ref": "main", **extra}),
    ):
        response = client.request(method, f"{API_PREFIX}{path}", json=body, headers=HEADERS)
        assert response.status_code == 422, (path, response.text)
        assert "attacker" not in response.text
    stored = client.get(f"{API_PREFIX}/cloud/repositories/{repo_id}", headers=HEADERS)
    assert "attacker" not in stored.text and "base_url" not in stored.text


@pytest.mark.parametrize(
    "label",
    [
        "unlisted",
        "GITLAB-COM",
        "gitlab.com",
        "https://git.corp.example.com",
        "//attacker.example.net",
        "corp ",
        "corp/../x",
        "169.254.169.254",
        "localhost",
        "",
    ],
)
def test_a_label_outside_the_allowlist_is_a_422_on_provider_instance_only(
    monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    client = _api(monkeypatch)
    body = _repo_body(provider_id="gitlab", provider_instance=label, credential_ref=CORP_REF)
    response = _connect(client, body)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    paths = [d["loc"][-1] for d in response.json()["error"]["details"]]
    assert paths == ["provider_instance"]
    if label:
        assert label not in response.text
    assert client.get(f"{API_PREFIX}/cloud/repositories", headers=HEADERS).json() == []


def test_label_lookup_never_resolves_a_url_or_a_near_miss() -> None:
    urls = build_gitlab_base_urls(_settings("test"))
    for label in ("Corp", "corp ", "gitlab.com", "https://gitlab.com", "", "gitlab-com/"):
        assert lookup_base_url(urls, label) is None
    assert lookup_base_url(urls, "corp") is not None


def test_credential_and_canary_values_never_appear_in_api_bodies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _api(monkeypatch)
    texts: list[str] = []
    for body in (
        _repo_body(),
        _repo_body(full_name="../.."),
        _repo_body(credential_ref=CANARY),
        _repo_body(credential_ref="NOT_LISTED_TOKEN"),
        _repo_body(provider_id="gitlab", provider_instance="corp", credential_ref=CORP_REF),
        _repo_body(base_url=CANARY),
    ):
        texts.append(_connect(client, body).text)
    for path in ("/cloud/repositories", "/cloud/capabilities"):
        texts.append(client.get(f"{API_PREFIX}{path}", headers=HEADERS).text)
    assert not any(CANARY in text for text in texts)


# --- 4. Allowlist grammar: violations not yet covered --------------------------------------

URLS = "ZOGO_CLOUD_GITLAB_BASE_URLS"


@pytest.mark.parametrize(
    "value",
    [
        "corp=https://git_corp.example.com",
        "corp=https://git.example.com:abc",
        "corp=https://git.example.com:-1",
        "corp=https://[2606:4700::1]",
        "corp=https://[::ffff:127.0.0.1]",
        "corp=https://0x7f.0.0.1",
        "corp=https://127.1",
        "corp=https://git.example.com\\@evil.example",
        "corp=https://git.example.com/a?b",
        "corp=https://git.example.com/%41",
        "corp=https://git.example.com/a;b",
        "corp=https://git.example.com/a\tb",
        "corp=https://gít.example.com",
        "corp=HTTPS//git.example.com",
        "corp = ",
        "corp==https://git.example.com",
        "co_rp=https://git.example.com",
        "corp=https://localhost",
        "corp=https://localhost:8443/gl",
        "corp=https://" + "a" * 63 + "." + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + ".io",
    ],
)
@pytest.mark.parametrize("env", ["staging", "production"])
def test_further_allowlist_grammar_violations_fail_in_strict_environments(
    value: str, env: str
) -> None:
    with pytest.raises(CloudSettingsError) as raised:
        load_cloud_settings(
            {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY, "ZOGO_ENV": env, URLS: value}
        )
    assert raised.value.variables == (URLS,)
    assert value not in str(raised.value)


def test_allowlist_boundaries_are_exact() -> None:
    def load(value: str, env: str = "production") -> CloudSettings:
        return load_cloud_settings(
            {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY, "ZOGO_ENV": env, URLS: value}
        )

    host_253 = ".".join(["a" * 63] * 3 + ["b" * 61])
    assert len(host_253) == 253
    assert load(f"corp=https://{host_253}").gitlab_instances[0].base_url.endswith(host_253)
    with pytest.raises(CloudSettingsError):
        load(f"corp=https://{host_253}b")
    assert load("c" + "a" * 31 + "=https://git.example.com").gitlab_instances
    assert load("corp=https://git.example.com:1").gitlab_instances
    assert load("corp=https://git.example.com:65535").gitlab_instances
    assert load("corp=https://git.example.com/").gitlab_instances[0].base_url == (
        "https://git.example.com"
    )
    assert load("corp=http://127.0.0.1:9", "test").gitlab_instances


# --- 5. Transport -------------------------------------------------------------------------


class Rig:
    def __init__(
        self,
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        env: str = "test",
        addresses: Sequence[str] = (PUBLIC,),
        wall: float = 1_700_000_000.0,
        rng: random.Random | None = None,
        environ: dict[str, str] | None = None,
    ) -> None:
        self.settings = _settings(env)
        self.requests: list[httpx.Request] = []
        self.resolved: list[str] = []
        self.sleeps, sleeper = _no_sleep()
        self.now = [0.0]
        self.redactor = Redactor(env={})
        self.environ_reads = 0
        base = ENVIRON if environ is None else environ

        class Counting(dict[str, str]):
            def get(inner, key: str, default: Any = None) -> Any:  # noqa: N805
                self.environ_reads += 1
                return dict.get(inner, key, default)

        def counting(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        def resolver(host: str) -> Sequence[str]:
            self.resolved.append(host)
            return tuple(addresses)

        async def advancing(seconds: float) -> None:
            self.now[0] += seconds
            await sleeper(seconds)

        self.client = ProviderHttpClient(
            self.settings,
            resolver=resolver,
            transport_factory=lambda host, addrs: httpx.MockTransport(counting),
            redactor=self.redactor,
            environ=Counting(base),
            clock=lambda: self.now[0],
            wall_clock=lambda: wall + self.now[0],
            sleeper=advancing,
            rng=rng or MaxRng(),
        )
        self.github = _github(self.settings)
        self.gitlab = _gitlab(self.settings, "gitlab-com", GL_REF)

    def get(self, ep: ProviderEndpoint | None = None, **kw: Any) -> ProviderResponse:
        return asyncio.run(self.client.get(ep or self.github, ("repos", "o", "n"), **kw))

    def error(self, ep: ProviderEndpoint | None = None, **kw: Any) -> ProviderError:
        with pytest.raises(ProviderError) as raised:
            self.get(ep, **kw)
        return raised.value


def test_method_allowlist_is_exactly_get_and_head_and_raises_before_any_activity() -> None:
    assert ALLOWED_METHODS == frozenset({"GET", "HEAD"})
    rig = Rig(lambda r: httpx.Response(200, json={}))
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT", "get", ""):
        with pytest.raises(ValueError):
            asyncio.run(rig.client.request(method, rig.github, ("repos",)))
    assert rig.requests == [] and rig.resolved == [] and rig.sleeps == []
    assert rig.environ_reads == 0  # the credential was not even read


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_never_followed(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"Location": "http://169.254.169.254/latest"})

    rig = Rig(handler)
    error = rig.error()
    assert (error.code, error.reason) == ("git_provider_unavailable", "redirect_not_followed")
    assert [r.url.host for r in rig.requests] == ["api.github.com"]
    assert rig.sleeps == [] and rig.resolved == ["api.github.com"]  # no retry, no second lookup


def test_oversized_body_is_aborted_without_reading_the_rest() -> None:
    settings = _settings()
    cap = settings.git_max_response_bytes
    pulled: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for index in range(1_000):
            pulled.append(index)
            yield b"z" * (cap // 4 + 1)

    rig = Rig(lambda r: httpx.Response(200, content=chunks()))
    error = rig.error()
    assert (error.code, error.reason) == ("git_provider_unavailable", "response_too_large")
    assert len(pulled) <= 6 and len(rig.requests) == 1


def test_declared_content_length_over_the_cap_is_rejected_before_streaming() -> None:
    cap = _settings().git_max_response_bytes
    rig = Rig(lambda r: httpx.Response(200, headers={"Content-Length": str(cap + 1)}, content=b""))
    assert rig.error().reason == "response_too_large"


def test_body_exactly_at_the_cap_is_accepted() -> None:
    cap = _settings().git_max_response_bytes
    rig = Rig(lambda r: httpx.Response(200, content=b" " * cap))
    assert len(rig.get().body) == cap


def test_blob_cap_is_the_encoded_size_and_overrun_is_a_flag_not_an_error() -> None:
    rig = Rig(lambda r: httpx.Response(200, content=b"A" * 200_000))
    assert rig.get(blob_max_bytes=1_000).oversized is True
    ok = Rig(lambda r: httpx.Response(200, content=b"A" * 1_400))
    assert ok.get(blob_max_bytes=1_000).oversized is False  # 1000 bytes encode to 1336


def _nested(depth: int, kind: str = "list") -> bytes:
    if kind == "list":
        return ("[" * depth + "]" * depth).encode()
    return ('{"a":' * depth + "1" + "}" * depth).encode()


@pytest.mark.parametrize("kind", ["list", "dict"])
def test_nesting_limit_boundary_through_the_client(kind: str) -> None:
    assert MAX_JSON_DEPTH == 64
    rig = Rig(lambda r: httpx.Response(200, content=_nested(64, kind)))
    assert rig.get().json() is not None
    deep = Rig(lambda r: httpx.Response(200, content=_nested(65, kind)))
    response = deep.get()  # the size cap is not the issue; parsing refuses it
    with pytest.raises(ProviderError) as raised:
        response.json()
    assert (raised.value.code, raised.value.reason) == (
        "git_provider_unavailable",
        "unexpected_response",
    )


def test_retry_schedule_with_a_fake_clock_is_exact() -> None:
    codes = iter([503, 500, 200])
    rig = Rig(lambda r: httpx.Response(next(codes), json={}))
    assert rig.get().status == 200
    assert rig.sleeps == [0.5, 1.0]  # backoff upper bounds with the maximal jitter
    assert rig.now[0] == 1.5 and len(rig.requests) == 3


def test_retry_after_raises_the_wait_and_exactly_30_is_honoured() -> None:
    codes = iter([429, 429, 200])
    rig = Rig(lambda r: httpx.Response(next(codes), headers={"Retry-After": "30"}, json={}))
    rig.get()
    assert rig.sleeps == [30.0, 30.0]
    short = iter([503, 200])
    quick = Rig(lambda r: httpx.Response(next(short), headers={"Retry-After": "0"}, json={}))
    quick.get()
    assert quick.sleeps == [0.5]  # backoff dominates a smaller Retry-After


def test_retry_after_http_date_is_honoured_relative_to_the_wall_clock() -> None:
    codes = iter([429, 200])
    date = "Tue, 14 Nov 2023 22:13:30 GMT"  # 1_700_000_010 s
    rig = Rig(lambda r: httpx.Response(next(codes), headers={"Retry-After": date}, json={}))
    rig.get()
    assert rig.sleeps == [10.0]


def test_deadline_ends_retries_when_the_next_wait_would_exceed_it() -> None:
    settings = _settings()
    budget = float(settings.git_operation_deadline_seconds)
    rig = Rig(lambda r: httpx.Response(503))
    rig.now[0] = 0.0
    original = rig.client.new_deadline

    def tight() -> http_client.OperationDeadline:
        deadline = original()
        rig.now[0] = budget - 0.4  # 0.4 s left: the 0.5 s backoff would use it up
        return deadline

    rig.client.new_deadline = tight  # type: ignore[method-assign]
    error = rig.error()
    assert error.reason == "server_error" and len(rig.requests) == 1 and rig.sleeps == []


def test_unavailable_wins_over_rate_limited_only_for_the_final_status() -> None:
    codes = iter([429, 503, 503])
    rig = Rig(lambda r: httpx.Response(next(codes)))
    error = rig.error()
    assert (error.code, error.reason) == ("git_provider_unavailable", "server_error")
    assert len(rig.requests) == 3


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000030"}, "wait"),
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000031"}, "fail"),
        ({"RateLimit-Remaining": "0", "RateLimit-Reset": "30"}, "wait"),
        ({"RateLimit-Remaining": "0", "RateLimit-Reset": "31"}, "fail"),
        (
            {"RateLimit-Remaining": "0", "RateLimit-ResetTime": "Tue, 14 Nov 2023 22:13:50 GMT"},
            "wait",
        ),
        (
            {"RateLimit-Remaining": "0", "RateLimit-ResetTime": "Tue, 14 Nov 2023 22:13:51 GMT"},
            "fail",
        ),
        ({"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "1700009999"}, "proceed"),
        ({"X-RateLimit-Remaining": "0"}, "proceed"),  # reset unknown: nothing to wait for
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1699999999"}, "proceed"),
        ({}, "proceed"),
    ],
)
def test_rate_limit_wait_versus_fail_at_the_30_second_boundary(
    headers: dict[str, str], expected: str
) -> None:
    rig = Rig(lambda r: httpx.Response(200, json={}, headers=headers))
    rig.get()
    if expected == "fail":
        assert rig.error().code == "git_provider_rate_limited"
        assert len(rig.requests) == 1 and rig.sleeps == []
    else:
        rig.get()
        assert len(rig.requests) == 2
        assert (len(rig.sleeps) == 1) is (expected == "wait")


def test_rate_limit_state_is_per_credential_and_per_provider_instance() -> None:
    headers = {"RateLimit-Remaining": "0", "RateLimit-Reset": "99"}
    rig = Rig(lambda r: httpx.Response(200, json={}, headers=headers))
    rig.get(rig.gitlab)
    assert rig.error(rig.gitlab).code == "git_provider_rate_limited"
    other = _gitlab(rig.settings, "corp", CORP_REF)
    rig.get(other)  # a different instance and credential is unaffected
    info = rig.client.rate_limit_info(rig.gitlab)
    assert info["source"] == "response_headers"
    dumped = json.dumps(info, default=str) + repr(rig.client.rate_limits.__dict__)
    assert CANARY not in dumped and str(TENANT) not in dumped


def test_get_error_while_waiting_is_not_sent_when_the_reset_is_distant() -> None:
    rig = Rig(
        lambda r: httpx.Response(
            429, headers={"RateLimit-Remaining": "0", "RateLimit-Reset": "600"}
        )
    )
    assert rig.error().code == "git_provider_rate_limited"
    assert len(rig.requests) == 1  # no retry: the stored state forbids the second request


# --- 6. Canary sweep ----------------------------------------------------------------------


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[float, dict[str, str]]] = []

    def add(self, value: float, attributes: dict[str, str] | None = None) -> None:
        self.calls.append((value, dict(attributes or {})))


def _boom(exc: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


ECHO = {"message": f"Bad credentials {CANARY}", "token": CANARY, "errors": [CANARY]}
ECHO_HEADERS = {"X-Echo": CANARY, "WWW-Authenticate": f'Bearer realm="{CANARY}"'}


def _respond(status: int, **headers: str) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json=ECHO, headers={**ECHO_HEADERS, **headers})


@dataclass(frozen=True)
class Outcome:
    name: str
    handler: Callable[[httpx.Request], httpx.Response]
    code: str | None  # expected ProviderError.code, None for success
    reason: str | None = None
    addresses: tuple[str, ...] = (PUBLIC,)
    env: str = "test"
    parse: bool = False


OUTCOMES = [
    Outcome(
        "success", lambda r: httpx.Response(200, json={"echo": "ok"}, headers=ECHO_HEADERS), None
    ),
    Outcome("401", _respond(401), "provider_credential_rejected"),
    Outcome("404", _respond(404), "repository_not_accessible"),
    Outcome("403", _respond(403), "repository_not_accessible"),
    Outcome(
        "403-remaining-0",
        _respond(403, **{"X-RateLimit-Remaining": "0"}),
        "git_provider_rate_limited",
    ),
    Outcome("403-retry-after", _respond(403, **{"Retry-After": "99"}), "git_provider_rate_limited"),
    Outcome("429", _respond(429), "git_provider_rate_limited"),
    Outcome("500", _respond(500), "git_provider_unavailable", "server_error"),
    Outcome("503", _respond(503), "git_provider_unavailable", "server_error"),
    Outcome("timeout", _boom(httpx.ReadTimeout(CANARY)), "git_provider_unavailable", "timeout"),
    Outcome("connect", _boom(httpx.ConnectError(CANARY)), "git_provider_unavailable", "network"),
    Outcome("oserror", _boom(OSError(CANARY)), "git_provider_unavailable", "network"),
    Outcome("ssl", _boom(ssl.SSLError(CANARY)), "git_provider_unavailable", "network"),
    Outcome(
        "redirect",
        _respond(302, Location=f"https://x.example/{CANARY}"),
        "git_provider_unavailable",
        "redirect_not_followed",
    ),
    Outcome(
        "too-large",
        lambda r: httpx.Response(
            200, content=CANARY.encode() * (_settings().git_max_response_bytes // len(CANARY) + 2)
        ),
        "git_provider_unavailable",
        "response_too_large",
    ),
    Outcome(
        "unexpected-status",
        _respond(418),
        "git_provider_unavailable",
        "unexpected_response",
    ),
    Outcome(
        "invalid-json",
        lambda r: httpx.Response(200, content=f"{{not json {CANARY}".encode()),
        "git_provider_unavailable",
        "unexpected_response",
        parse=True,
    ),
    Outcome(
        "blocked-address",
        _respond(200),
        "provider_base_url_not_allowed",
        None,
        addresses=("169.254.169.254", PUBLIC),
    ),
    Outcome(
        "blocked-private-production",
        _respond(200),
        "provider_base_url_not_allowed",
        None,
        addresses=("10.0.0.1",),
        env="production",
    ),
]


def _walk_texts(error: BaseException) -> list[str]:
    return [
        str(error),
        repr(error),
        " ".join(map(str, error.args)),
        json.dumps(vars(error), default=str),
        "".join(traceback.format_exception(error)),
        "".join(traceback.format_exception_only(error)),
    ]


def _event_payload(error: ProviderError) -> dict[str, object]:
    """Mission_Event / Audit_Event / Evidence_Item payload as an adapter builds it from a mapped
    error: public attributes only, never provider text."""
    return {
        "error_code": error.code,
        "reason": error.reason,
        "retry_after_seconds": error.retry_after_seconds,
        "http_status": error.http_status,
        "audit": provider_base_url_blocked_event("github", None, "10.0.0.0/8"),
    }


def test_canary_absent_from_every_observable_across_every_r24_9_outcome(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    requests_counter, waits_counter = Recorder(), Recorder()
    monkeypatch.setattr(http_client, "_git_requests", requests_counter)
    monkeypatch.setattr(http_client, "_rate_limit_waits", waits_counter)
    exporter = InMemorySpanExporter()
    configure_tracing(span_exporter=exporter)
    caplog.set_level(logging.DEBUG)
    texts: list[str] = []
    seen_codes: dict[str, str | None] = {}
    try:
        for outcome in OUTCOMES:
            rig = Rig(outcome.handler, env=outcome.env, addresses=outcome.addresses)
            rig.redactor = Redactor(env={})
            try:
                rig.get().json() if outcome.parse else rig.get()
                seen_codes[outcome.name] = None
            except ProviderError as error:
                seen_codes[outcome.name] = error.code
                assert error.reason == outcome.reason, outcome.name
                texts += _walk_texts(error)
                texts.append(json.dumps(_event_payload(error)))
            texts.append(json.dumps(rig.client.rate_limit_info(rig.github), default=str))
    finally:
        spans = exporter.get_finished_spans()
        reset_tracing()
    assert seen_codes == {o.name: o.code for o in OUTCOMES}
    texts.append(caplog.text + "".join(r.getMessage() for r in caplog.records))
    texts += [str(r.exc_text) + repr(r.args) for r in caplog.records]
    assert spans and {s.name for s in spans} == {"zogo.cloud.git_request"}
    for span in spans:
        texts.append(json.dumps(dict(span.attributes or {}), default=str))
        texts.append(str(span.status.description) + repr(span.events) + repr(span.links))
        assert span.events == ()
    texts.append(json.dumps(requests_counter.calls) + json.dumps(waits_counter.calls))
    assert requests_counter.calls  # the metric was recorded, and carries only a status class
    assert {a.get("status_class") for _, a in requests_counter.calls} <= {
        "2xx",
        "3xx",
        "4xx",
        "5xx",
        "error",
    }
    for text in texts:
        assert CANARY not in text
    # a canary placed in the redactor is masked in anything that is formatted while in flight
    probe = Redactor(env={})
    with probe.scoped_secret(CANARY):
        assert CANARY not in probe.redact_text(f"x {CANARY} y")
    assert CANARY in probe.redact_text(CANARY)  # unregistered again afterwards


def test_canary_secret_is_registered_with_the_redactor_for_each_failure_path() -> None:
    inside: list[str] = []
    for outcome in OUTCOMES:
        holder: list[Rig] = []

        def handler(
            request: httpx.Request, o: Outcome = outcome, h: list[Rig] = holder
        ) -> httpx.Response:
            inside.append(h[0].redactor.redact_text(f"leak {CANARY}"))
            return o.handler(request)

        rig = Rig(handler, env=outcome.env, addresses=outcome.addresses)
        holder.append(rig)
        try:
            rig.get()
        except ProviderError:
            pass
        assert rig.redactor.redact_text(CANARY) == CANARY, outcome.name  # always unregistered
    assert inside and all(CANARY not in text for text in inside)


def test_canary_not_in_log_records_when_the_transport_raises_with_the_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    rig = Rig(_boom(httpx.ConnectError(f"cannot reach host with {CANARY}")))
    error = rig.error()
    assert error.code == "git_provider_unavailable"
    assert CANARY not in caplog.text and CANARY not in "".join(_walk_texts(error))
    assert error.__cause__ is None and error.__suppress_context__


# --- 7. Tenant isolation with a counting transport -----------------------------------------


class NotFound(Exception):
    pass


@dataclass(frozen=True)
class DispatchRecord:
    tenant_id: UUID
    repository_id: UUID


class ScopedGitReader:
    """The call order R24.16 requires: resolve the connection inside the caller's tenant first,
    then (and only then) send a provider request through the shared client."""

    def __init__(self, store: CloudStore, client: ProviderHttpClient, ep: ProviderEndpoint) -> None:
        self.store, self.client, self.ep = store, client, ep

    async def read(
        self, tenant: UUID, repository_id: UUID, ep: ProviderEndpoint | None = None
    ) -> None:
        try:
            row = self.store.repository(tenant, repository_id)
        except KeyError:
            raise NotFound from None
        await self.client.get(ep or self.ep, ("repos", row.full_name))

    async def read_scan_import(self, tenant: UUID, scan_import_id: UUID) -> None:
        for repository in self.store.repositories(tenant):
            for item in self.store.scan_imports(tenant, repository.repository_id):
                if item.import_id == scan_import_id:
                    return await self.read(tenant, repository.repository_id)
        raise NotFound

    async def read_finding(self, tenant: UUID, finding_id: UUID) -> None:
        try:
            self.store.finding(tenant, finding_id)
        except KeyError:
            raise NotFound from None
        await self.client.get(self.ep, ("repos", "o", "n"))

    async def read_dispatch(self, dispatch: DispatchRecord) -> None:
        row = self.store.repository(dispatch.tenant_id, dispatch.repository_id)
        if row.repository_id != dispatch.repository_id:  # pragma: no cover - defensive
            raise NotFound
        await self.client.get(self.ep, ("repos", row.full_name))


def _tenant_fixture() -> tuple[Rig, ScopedGitReader, CloudStore, UUID, UUID, Any, Any, UUID]:
    rig = Rig(lambda r: httpx.Response(200, json={}))
    store = CloudStore()
    tenant_a, tenant_b = uuid4(), uuid4()
    repository = store.add_repository(
        tenant_a,
        {
            "provider_id": "local_fixture",
            "full_name": "demo/project",
            "credential_ref": "ZOGO_CLOUD_READ_TOKEN",
            "default_branch": "main",
            "criticality": "medium",
        },
        correlation_id="corr",
    )
    imported = store.add_scan_import(
        tenant_a,
        repository.repository_id,
        "sarif",
        {"version": "2.1.0", "runs": [{"results": []}]},
        "zogo-local",
        "a",
    )
    finding = FindingRecord(
        finding_id=uuid4(),
        snapshot_id=uuid4(),
        finding_type="vulnerable_dependency",
        rule_id="DEP-01",
        severity="high",
        title="Fixture finding",
        locator_key="pkg@1.0.0",
        evidence_ids=[uuid4()],
    )
    store._findings[(str(tenant_a), "cloud", finding.finding_id)] = finding  # noqa: SLF001
    reader = ScopedGitReader(store, rig.client, rig.github)
    return rig, reader, store, tenant_a, tenant_b, repository, imported, finding.finding_id


def test_tenant_b_naming_tenant_a_identifiers_sends_zero_provider_requests() -> None:
    rig, reader, _, tenant_a, tenant_b, repository, imported, finding_id = _tenant_fixture()
    for call in (
        reader.read(tenant_b, repository.repository_id),
        reader.read_scan_import(tenant_b, imported.import_id),
        reader.read_finding(tenant_b, finding_id),
        reader.read(tenant_b, uuid4()),
    ):
        with pytest.raises(NotFound):
            asyncio.run(call)
    assert rig.requests == [] and rig.resolved == [] and rig.environ_reads == 0
    # positive control: the owning tenant does reach the provider through the same counter
    asyncio.run(reader.read(tenant_a, repository.repository_id))
    asyncio.run(reader.read_scan_import(tenant_a, imported.import_id))
    asyncio.run(reader.read_finding(tenant_a, finding_id))
    assert len(rig.requests) == 3


def test_dispatch_record_of_another_tenant_sends_zero_provider_requests() -> None:
    rig, reader, _, tenant_a, tenant_b, repository, _, _ = _tenant_fixture()
    with pytest.raises(KeyError):
        asyncio.run(reader.read_dispatch(DispatchRecord(tenant_b, repository.repository_id)))
    assert rig.requests == [] and rig.resolved == []
    asyncio.run(reader.read_dispatch(DispatchRecord(tenant_a, repository.repository_id)))
    assert len(rig.requests) == 1


@pytest.mark.parametrize(
    ("provider_id", "instance", "ref"),
    [
        ("github", None, GL_REF),  # bound to gitlab
        ("github", None, CORP_REF),
        ("github", None, "NOT_LISTED_TOKEN"),
        ("gitlab", "gitlab-com", GH_REF),  # bound to github
        ("gitlab", "gitlab-com", CORP_REF),  # bound to another instance
        ("gitlab", "corp", GL_REF),
        ("gitlab", "corp", GH_REF),
    ],
)
def test_credential_ref_of_another_binding_sends_zero_provider_requests(
    provider_id: str, instance: str | None, ref: str
) -> None:
    rig = Rig(lambda r: httpx.Response(200, json={}))
    if provider_id == "github":
        ep = _github(rig.settings, ref)
    else:
        assert instance is not None
        ep = _gitlab(rig.settings, instance, ref)
    with pytest.raises(ProviderError) as raised:
        asyncio.run(rig.client.get(ep, ("repos", "o", "n")))
    assert raised.value.code == "credential_ref_unknown"
    assert rig.requests == [] and rig.resolved == []
    assert CANARY not in "".join(_walk_texts(raised.value))
    assert str(raised.value) == "credential_ref_unknown"  # identical for every mismatch
