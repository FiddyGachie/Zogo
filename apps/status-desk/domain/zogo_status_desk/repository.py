from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Component:
    component_id: UUID
    tenant_id: UUID
    app_id: str
    name: str
    status: str


class TenantRepository(Protocol):
    def list_components(self, tenant_id: UUID) -> tuple[Component, ...]: ...


class DemoComponentRepository:
    """Serves the fixed demo components for whichever tenant the server resolved.

    The caller (route) has already proven the tenant is a member context with a Status Desk
    installation; the rows are materialised per requested tenant so none is shared by identity.
    """

    def list_components(self, tenant_id: UUID) -> tuple[Component, ...]:
        from .demo_data import component_rows

        return tuple(
            Component(
                component_id=UUID(str(row["component_id"])),
                tenant_id=tenant_id,
                app_id="status_desk",
                name=str(row["name"]),
                status=str(row["status"]),
            )
            for row in component_rows()
        )


class InMemoryTenantRepository:
    def __init__(self, components: tuple[Component, ...]) -> None:
        self._components = components

    def list_components(self, tenant_id: UUID) -> tuple[Component, ...]:
        return tuple(item for item in self._components if item.tenant_id == tenant_id)
