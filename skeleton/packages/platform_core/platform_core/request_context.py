"""Request_Context and the platform directory interface (Requirements 5.3, 5.8, 18.5).

``RequestContext`` is derived on the server only: from the validated Identity, the persisted
Memberships, the tenant selector header and the route. ``PlatformDirectory`` is the read port the
API uses for that derivation, so the HTTP layer never touches a session or an engine.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from platform_core.permissions import Role
from platform_core.tenant_resolution import Membership


@dataclass(frozen=True)
class RequestContext:
    """Server-derived context for one request. ``app_id`` is set on app-scoped routes only."""

    subject: str
    issuer: str
    tenant_id: UUID
    tenant_name: str
    app_id: str | None
    role: Role
    correlation_id: str


class PlatformDirectory(Protocol):
    """Reads that build a Request_Context. Both calls are synchronous and blocking."""

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        """Memberships of one Identity_Key, through ``platform.memberships_for_subject``."""
        ...

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        """``app_id`` values installed for ``tenant_id``, sorted."""
        ...


__all__ = ["PlatformDirectory", "RequestContext"]
