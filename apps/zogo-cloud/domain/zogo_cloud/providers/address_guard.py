"""Blocked_Address_Range classification and validated resolution (Requirement 27, criteria 3-4).

``classify`` is pure and deterministic. Resolution is injected through ``Resolver`` so tests never
touch DNS. The functions return the validated addresses so the transport can connect to one of
them without a second lookup.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence

IPv4 = ipaddress.IPv4Address
IPv6 = ipaddress.IPv6Address

Resolver = Callable[[str], Sequence[str]]
"""Maps a host name to every textual IPv4 and IPv6 address (one call per connection)."""

_LOCAL_ENVIRONMENTS = frozenset({"local", "test"})

_ALWAYS_V4 = tuple(
    ipaddress.IPv4Network(n) for n in ("0.0.0.0/8", "169.254.0.0/16", "224.0.0.0/4", "240.0.0.0/4")
)
_ALWAYS_V6 = tuple(ipaddress.IPv6Network(n) for n in ("::/128", "fe80::/10", "ff00::/8"))
_STRICT_V4 = tuple(
    ipaddress.IPv4Network(n)
    for n in (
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
    )
)
_STRICT_V6 = tuple(ipaddress.IPv6Network(n) for n in ("::1/128", "fc00::/7", "2001:db8::/32"))

_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_SIXTO4 = ipaddress.IPv6Network("2002::/16")


class AddressGuardError(Exception):
    """Base class; messages never contain a host or address."""


class AddressBlockedError(AddressGuardError):
    """A resolved address lies in a Blocked_Address_Range; carries the range name only."""

    def __init__(self, range_name: str) -> None:
        super().__init__("provider address is blocked")
        self.range_name = range_name


class AddressResolutionError(AddressGuardError):
    """The host did not resolve to any usable address."""

    def __init__(self) -> None:
        super().__init__("provider host did not resolve")


def is_strict_environment(env: str) -> bool:
    """Every environment other than ``local`` and ``test`` applies the full range list."""
    return env not in _LOCAL_ENVIRONMENTS


def _embedded_ipv4(ip: IPv6) -> IPv4 | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return IPv4(int(ip) & 0xFFFFFFFF)
    if ip in _SIXTO4:
        return IPv4((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def classify(ip: IPv4 | IPv6, env: str) -> str | None:
    """Return the name of the matching Blocked_Address_Range, or ``None`` when allowed."""
    if isinstance(ip, IPv6):
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return classify(embedded, env)
        networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = _ALWAYS_V6
        if is_strict_environment(env):
            networks += _STRICT_V6
    else:
        networks = _ALWAYS_V4
        if is_strict_environment(env):
            networks += _STRICT_V4
    for network in networks:
        if ip in network:
            return str(network)
    return None


def parse_address(text: str) -> IPv4 | IPv6:
    """Parse a resolver result; an IPv6 zone id is dropped. Raises ``ValueError`` if invalid."""
    return ipaddress.ip_address(text.partition("%")[0])


def validate_addresses(addresses: Sequence[str], env: str) -> tuple[str, ...]:
    """Check every address (not only the first) and return them in resolver order."""
    parsed: list[tuple[str, IPv4 | IPv6]] = []
    for text in addresses:
        try:
            parsed.append((text, parse_address(text)))
        except ValueError:
            raise AddressResolutionError() from None
    if not parsed:
        raise AddressResolutionError()
    for _, ip in parsed:
        blocked = classify(ip, env)
        if blocked is not None:
            raise AddressBlockedError(blocked)
    return tuple(text for text, _ in parsed)


def resolve_validated(host: str, env: str, resolver: Resolver) -> tuple[str, ...]:
    """Resolve ``host`` once through ``resolver`` and refuse if any address is blocked."""
    try:
        addresses = resolver(host)
    except OSError:
        raise AddressResolutionError() from None
    return validate_addresses(addresses, env)


def system_resolver(host: str) -> tuple[str, ...]:
    """Resolve all A and AAAA records with ``getaddrinfo``; raises ``OSError`` on failure."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    seen: dict[str, None] = {}
    for info in infos:
        seen[str(info[4][0])] = None
    return tuple(seen)
