"""Fixed identifiers and rows for the demo seed (Requirement 14.6).

The UUIDs are literals so every environment, test and later spec refers to the same rows. All
seeded memberships use ``LOCAL_ISSUER``, the issuer of Local_Test_Auth (Requirement 4.7), so a
seed subject can never collide with an OIDC subject.
"""

from __future__ import annotations

from typing import Final, NamedTuple
from uuid import UUID

LOCAL_ISSUER: Final = "zogo-local"

TENANT_ALPHA_ID: Final = UUID("00000000-0000-4000-8000-00000000a001")
TENANT_BETA_ID: Final = UUID("00000000-0000-4000-8000-00000000b001")


class SeedTenant(NamedTuple):
    id: UUID
    name: str


class SeedMembership(NamedTuple):
    id: UUID
    tenant_id: UUID
    subject: str
    role: str


class SeedInstallation(NamedTuple):
    id: UUID
    tenant_id: UUID
    app_id: str


TENANTS: Final[tuple[SeedTenant, ...]] = (
    SeedTenant(TENANT_ALPHA_ID, "tenant_alpha"),
    SeedTenant(TENANT_BETA_ID, "tenant_beta"),
)

MEMBERSHIPS: Final[tuple[SeedMembership, ...]] = (
    SeedMembership(UUID("00000000-0000-4000-8000-00000000c001"), TENANT_ALPHA_ID, "alice", "owner"),
    SeedMembership(UUID("00000000-0000-4000-8000-00000000c002"), TENANT_ALPHA_ID, "bob", "member"),
    SeedMembership(UUID("00000000-0000-4000-8000-00000000c003"), TENANT_BETA_ID, "carol", "owner"),
    SeedMembership(UUID("00000000-0000-4000-8000-00000000c004"), TENANT_ALPHA_ID, "dave", "member"),
    SeedMembership(UUID("00000000-0000-4000-8000-00000000c005"), TENANT_BETA_ID, "dave", "member"),
)

INSTALLATIONS: Final[tuple[SeedInstallation, ...]] = (
    SeedInstallation(UUID("00000000-0000-4000-8000-00000000d001"), TENANT_ALPHA_ID, "cloud"),
    SeedInstallation(UUID("00000000-0000-4000-8000-00000000d002"), TENANT_ALPHA_ID, "home"),
    SeedInstallation(UUID("00000000-0000-4000-8000-00000000d003"), TENANT_BETA_ID, "cloud"),
    SeedInstallation(UUID("00000000-0000-4000-8000-00000000d004"), TENANT_BETA_ID, "home"),
    # Status Desk is installed for tenant_alpha only, so tenant_beta shows the not-installed path.
    SeedInstallation(UUID("00000000-0000-4000-8000-00000000d005"), TENANT_ALPHA_ID, "status_desk"),
)

SEEDED_TABLES: Final[tuple[str, ...]] = (
    "platform.tenant",
    "platform.membership",
    "platform.app_installation",
)
