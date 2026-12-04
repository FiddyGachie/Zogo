"""Service layer for {{app_title}}. Business rules live here, never in route handlers.

Pattern:

* The service takes a repository (the Protocol from ``repositories``) in ``__init__``.
* Every public method takes ``tenant_id`` first. Callers pass ``RequestContext.tenant_id``,
  which the platform derives server-side. Never pass a tenant taken from a request body.
* Rule violations raise ``{{AppTitle}}DomainError`` with a stable machine-readable ``code``.
  Routes translate the code to an ``ApiError``.
"""

from __future__ import annotations

from functools import lru_cache
from uuid import UUID

# The module import keeps the import order valid for every app name (ruff sorts imported names).
from . import repositories
from .models import {{AppTitle}}Item, {{AppTitle}}ItemCreate
from .repositories import {{AppTitle}}Repository


class {{AppTitle}}DomainError(Exception):
    """A business-rule violation. ``code`` is stable and safe to show to clients."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class {{AppTitle}}Service:
    def __init__(self, repo: {{AppTitle}}Repository) -> None:
        self._repo = repo

    def list_items(self, tenant_id: UUID) -> list[{{AppTitle}}Item]:
        return self._repo.list_items(tenant_id)

    def get_item(self, tenant_id: UUID, item_id: UUID) -> {{AppTitle}}Item:
        item = self._repo.get_item(tenant_id, item_id)
        if item is None:
            raise {{AppTitle}}DomainError("item_not_found")
        return item

    def create_item(self, tenant_id: UUID, data: {{AppTitle}}ItemCreate) -> {{AppTitle}}Item:
        """Create an item. Example rule: names are unique within one tenant, not across tenants.

        Add idempotency-key handling here before any external side effect, and route
        write-capable tool calls through the platform approval flow instead of calling them
        directly.
        """
        if any(row.name == data.name for row in self._repo.list_items(tenant_id)):
            raise {{AppTitle}}DomainError("item_name_exists")
        return self._repo.create_item(tenant_id, data)


@lru_cache(maxsize=1)
def default_service() -> {{AppTitle}}Service:
    """Process-wide service shared by the routes and the tool adapter.

    Swap the in-memory repository for a SQL-backed one here. Call
    ``default_service.cache_clear()`` in tests.
    """
    return {{AppTitle}}Service(repositories.InMemory{{AppTitle}}Repository())
