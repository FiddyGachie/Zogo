"""Domain models for {{app_title}}.

Pattern: strict Pydantic models (``extra="forbid"``), one entity model per concept plus one
``*Create`` input model. The input model carries only what the caller may choose. The service
adds ``id``, ``tenant_id`` and ``created_at`` from server-side state, so a client can never
supply a tenant.

Replace the example entity with your own.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class {{AppTitle}}Item(BaseModel):
    """Example tenant-owned entity. Every tenant-owned row carries ``tenant_id``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    tenant_id: UUID
    name: str = Field(min_length=1, max_length=200)
    created_at: AwareDatetime


class {{AppTitle}}ItemCreate(BaseModel):
    """Input for creating a ``{{AppTitle}}Item``. No id, tenant or timestamp."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
