"""Mission identity-key value objects."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IdentityKey:
    issuer: str
    subject: str


def same_identity(a: IdentityKey, b: IdentityKey) -> bool:
    return a.issuer == b.issuer and a.subject == b.subject


def system_identity(worker_id: str) -> IdentityKey:
    return IdentityKey(issuer="zogo-system", subject=worker_id)
