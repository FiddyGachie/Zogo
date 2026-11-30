"""Pure tenant resolution from an Identity's memberships (Requirements 3.5, 5.4 to 5.7).

``resolve_tenant`` has no I/O. The membership lookup is injected through ``MembershipLookup`` so
the caller can back it with ``platform.memberships_for_subject(issuer, subject)``. The lookup
receives only the validated Identity key, never a request-supplied value.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from platform_core.auth import Identity
from platform_core.permissions import Role


@dataclass(frozen=True)
class Membership:
    tenant_id: UUID
    tenant_name: str
    role: Role


class TenantResolutionError(Exception):
    """Base class. ``code`` is the error-code table entry the API maps it to."""

    code: str = "internal_error"

    def __init__(self) -> None:
        super().__init__(self.code)


class TenantNotPermitted(TenantResolutionError):
    code = "tenant_not_permitted"


class TenantSelectionRequired(TenantResolutionError):
    code = "tenant_selection_required"


class NoMembership(TenantResolutionError):
    code = "no_membership"


class MembershipLookup(Protocol):
    """Loads the memberships held by one Identity_Key ``(issuer, subject)``."""

    def __call__(self, issuer: str, subject: str) -> Sequence[Membership]: ...


def load_memberships(lookup: MembershipLookup, identity: Identity) -> Sequence[Membership]:
    """Call the injected lookup with the validated Identity key only."""
    return lookup(identity.issuer, identity.subject)


def _parse_selector(selector: str | UUID) -> UUID | None:
    if isinstance(selector, UUID):
        return selector
    try:
        return UUID(selector.strip())
    except ValueError:
        return None


def resolve_tenant(memberships: Sequence[Membership], selector: str | UUID | None) -> Membership:
    """Pick the membership for a request.

    A selector of ``None`` means the header is absent. Any present selector, including an empty or
    malformed one, must match a held membership, otherwise ``TenantNotPermitted`` is raised.
    """
    if not memberships:
        raise NoMembership
    if selector is not None:
        wanted = _parse_selector(selector)
        for membership in memberships:
            if wanted is not None and membership.tenant_id == wanted:
                return membership
        raise TenantNotPermitted
    if len(memberships) == 1:
        return memberships[0]
    raise TenantSelectionRequired


__all__ = [
    "Membership",
    "MembershipLookup",
    "NoMembership",
    "TenantNotPermitted",
    "TenantResolutionError",
    "TenantSelectionRequired",
    "load_memberships",
    "resolve_tenant",
]
