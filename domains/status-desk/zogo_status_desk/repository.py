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


class InMemoryTenantRepository:
    def __init__(self, components: tuple[Component, ...]) -> None:
        self._components = components

    def list_components(self, tenant_id: UUID) -> tuple[Component, ...]:
        return tuple(item for item in self._components if item.tenant_id == tenant_id)
