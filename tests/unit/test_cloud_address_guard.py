"""Address guard and base-URL mapping tests (Requirement 27; exhaustive table is task 28.3)."""

from __future__ import annotations

import base64
import ipaddress
import logging
from collections.abc import Sequence
from typing import Any

import pytest
from zogo_cloud.providers.address_guard import (
    AddressBlockedError,
    AddressResolutionError,
    classify,
    resolve_validated,
)
from zogo_cloud.providers.base_urls import (
    ProviderBaseUrlBlocked,
    build_github_base_url,
    build_gitlab_base_urls,
    check_startup_hosts,
    lookup_base_url,
    provider_base_url_blocked_event,
)
from zogo_cloud.settings import CloudSettings, load_cloud_settings

KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")

ALWAYS = [
    ("0.0.0.0", "0.0.0.0/8"),  # noqa: S104
    ("0.255.255.255", "0.0.0.0/8"),
    ("169.254.169.254", "169.254.0.0/16"),
    ("224.0.0.1", "224.0.0.0/4"),
    ("239.255.255.255", "224.0.0.0/4"),
    ("240.0.0.0", "240.0.0.0/4"),
    ("255.255.255.255", "240.0.0.0/4"),
    ("::", "::/128"),
    ("fe80::1", "fe80::/10"),
    ("febf::1", "fe80::/10"),
    ("ff02::1", "ff00::/8"),
]
STRICT = [
    ("127.0.0.1", "127.0.0.0/8"),
    ("10.1.2.3", "10.0.0.0/8"),
    ("172.16.0.0", "172.16.0.0/12"),
    ("172.31.255.255", "172.16.0.0/12"),
    ("192.168.1.1", "192.168.0.0/16"),
    ("100.64.0.1", "100.64.0.0/10"),
    ("192.0.0.5", "192.0.0.0/24"),
    ("192.0.2.1", "192.0.2.0/24"),
    ("198.19.255.255", "198.18.0.0/15"),
    ("198.51.100.9", "198.51.100.0/24"),
    ("203.0.113.9", "203.0.113.0/24"),
    ("::1", "::1/128"),
    ("fd00::1", "fc00::/7"),
    ("2001:db8::1", "2001:db8::/32"),
]
OUTSIDE = [
    "8.8.8.8",
    "172.15.255.255",
    "172.32.0.0",
    "100.63.255.255",
    "100.128.0.0",
    "198.17.255.255",
    "198.20.0.0",
    "223.255.255.255",
    "1.0.0.0",
    "2001:db9::1",
    "2606:4700::1",
    "fbff::1",
    "fe00::1",
]
ENVS = ["local", "test", "staging", "production"]


@pytest.mark.parametrize("env", ENVS)
@pytest.mark.parametrize(("text", "name"), ALWAYS)
def test_always_blocked_ranges(text: str, name: str, env: str) -> None:
    assert classify(ipaddress.ip_address(text), env) == name


@pytest.mark.parametrize(("text", "name"), STRICT)
def test_strict_ranges_only_outside_local_and_test(text: str, name: str) -> None:
    ip = ipaddress.ip_address(text)
    assert classify(ip, "local") is None
    assert classify(ip, "test") is None
    assert classify(ip, "staging") == name
    assert classify(ip, "production") == name


@pytest.mark.parametrize("env", ENVS)
@pytest.mark.parametrize("text", OUTSIDE)
def test_addresses_just_outside_are_allowed(text: str, env: str) -> None:
    assert classify(ipaddress.ip_address(text), env) is None


@pytest.mark.parametrize(
    ("text", "env", "expected"),
    [
        ("::ffff:169.254.169.254", "local", "169.254.0.0/16"),
        ("::ffff:127.0.0.1", "local", None),
        ("::ffff:127.0.0.1", "production", "127.0.0.0/8"),
        ("::ffff:8.8.8.8", "production", None),
        ("64:ff9b::a9fe:a9fe", "test", "169.254.0.0/16"),
        ("64:ff9b::7f00:1", "staging", "127.0.0.0/8"),
        ("64:ff9b::808:808", "production", None),
        ("2002:7f00:1::", "production", "127.0.0.0/8"),
        ("2002:a9fe:a9fe::1", "local", "169.254.0.0/16"),
        ("2002:0808:0808::1", "production", None),
    ],
)
def test_embedded_ipv4_is_classified_by_the_embedded_address(
    text: str, env: str, expected: str | None
) -> None:
    assert classify(ipaddress.ip_address(text), env) == expected


class _Resolver:
    def __init__(self, *addresses: str) -> None:
        self.addresses = addresses
        self.calls: list[str] = []

    def __call__(self, host: str) -> Sequence[str]:
        self.calls.append(host)
        return self.addresses


def _resolver(*addresses: str) -> _Resolver:
    return _Resolver(*addresses)


def test_host_with_public_and_private_address_is_rejected_in_any_order() -> None:
    for order in (("8.8.8.8", "10.0.0.1"), ("10.0.0.1", "8.8.8.8")):
        with pytest.raises(AddressBlockedError) as info:
            resolve_validated("git.example.com", "production", _resolver(*order))
        assert info.value.range_name == "10.0.0.0/8"
        assert "git.example.com" not in str(info.value)


def test_public_then_always_blocked_is_rejected_even_in_local() -> None:
    with pytest.raises(AddressBlockedError):
        resolve_validated("h.example", "local", _resolver("8.8.8.8", "169.254.169.254"))


def test_public_addresses_are_returned_and_resolved_once() -> None:
    resolver = _resolver("8.8.8.8", "2606:4700::1%eth0")
    assert resolve_validated("h.example", "production", resolver)[0] == "8.8.8.8"
    assert resolver.calls == ["h.example"]


def test_empty_or_failed_resolution_raises_resolution_error() -> None:
    with pytest.raises(AddressResolutionError):
        resolve_validated("h.example", "production", _resolver())

    def failing(host: str) -> Sequence[str]:
        raise OSError(host)

    with pytest.raises(AddressResolutionError):
        resolve_validated("h.example", "production", failing)


def _settings(env: str, **updates: str) -> CloudSettings:
    return load_cloud_settings(
        {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY, "ZOGO_ENV": env, **updates}
    )


def test_label_lookup_and_frozen_mapping() -> None:
    settings = _settings("local", ZOGO_CLOUD_GITLAB_BASE_URLS="corp=https://git.example.com/gitlab")
    urls = build_gitlab_base_urls(settings)
    assert set(urls) == {"gitlab-com", "corp"}
    assert urls["gitlab-com"].url == "https://gitlab.com"
    corp = lookup_base_url(urls, "corp")
    assert corp is not None
    assert (corp.host, corp.path_prefix, corp.scheme) == ("git.example.com", "/gitlab", "https")
    assert lookup_base_url(urls, "other") is None
    assert lookup_base_url(urls, "https://evil.example") is None
    mutable: Any = urls
    with pytest.raises(TypeError):
        mutable["x"] = corp
    with pytest.raises(TypeError):
        del mutable["corp"]
    frozen: Any = corp
    with pytest.raises(ValueError, match="frozen|immutable"):
        frozen.url = "https://evil.example"
    assert build_github_base_url(settings).url == "https://api.github.com"


def test_startup_check_exits_on_blocked_and_skips_local() -> None:
    env = {"ZOGO_CLOUD_GITLAB_BASE_URLS": "corp=https://git.example.com"}
    prod = _settings("production", **env)
    with pytest.raises(ProviderBaseUrlBlocked) as info:
        check_startup_hosts(prod, _resolver("10.0.0.5"))
    assert info.value.variable == "ZOGO_CLOUD_GITLAB_BASE_URLS"
    assert info.value.range_name == "10.0.0.0/8"
    assert "git.example.com" not in str(info.value)
    resolver = _resolver("10.0.0.5")
    check_startup_hosts(_settings("local", **env), resolver)
    assert resolver.calls == []


def test_startup_check_warns_with_variable_name_only(caplog: pytest.LogCaptureFixture) -> None:
    def failing(host: str) -> Sequence[str]:
        raise OSError(host)

    prod = _settings("production", ZOGO_CLOUD_GITLAB_BASE_URLS="corp=https://git.example.com")
    with caplog.at_level(logging.WARNING):
        check_startup_hosts(prod, failing)
    assert "ZOGO_CLOUD_GITLAB_BASE_URLS" in caplog.text
    assert "git.example.com" not in caplog.text


def test_audit_event_payload_has_no_host_or_address() -> None:
    event = provider_base_url_blocked_event("gitlab", "corp", "10.0.0.0/8")
    assert event == {
        "action": "provider_base_url_blocked",
        "provider_id": "gitlab",
        "provider_instance": "corp",
        "range_name": "10.0.0.0/8",
    }
