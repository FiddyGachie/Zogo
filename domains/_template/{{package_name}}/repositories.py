"""Repository interface and in-memory implementation for {{app_title}}.

Pattern:

1. A typed ``Protocol`` is the only thing the service layer knows about storage.
2. ``InMemory{{AppTitle}}Repository`` serves local development and unit tests. It holds data per
   process: the API and the mission worker do not share it. It is not a production store.
3. Add a SQL repository later that implements the same Protocol and swap it in
   ``services.default_service``. No other layer changes.

Every method takes ``tenant_id`` and must never return another tenant's rows.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from .models import {{AppTitle}}Item, {{AppTitle}}ItemCreate


class {{AppTitle}}Repository(Protocol):
    def list_items(self, tenant_id: UUID) -> list[{{AppTitle}}Item]:
        """Items of ``tenant_id`` ordered by ``created_at`` ascending."""
        ...

    def get_item(self, tenant_id: UUID, item_id: UUID) -> {{AppTitle}}Item | None:
        """The item, or ``None`` when absent or owned by another tenant."""
        ...

    def create_item(self, tenant_id: UUID, data: {{AppTitle}}ItemCreate) -> {{AppTitle}}Item:
        """Persist and return the full entity with generated ``id`` and ``created_at``."""
        ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


class InMemory{{AppTitle}}Repository:
    """Lock-protected dictionary store. ``clock`` is injectable for deterministic tests."""

    def __init__(self, clock: Callable[[], datetime] = _utc_now) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._rows: dict[UUID, {{AppTitle}}Item] = {}

    def list_items(self, tenant_id: UUID) -> list[{{AppTitle}}Item]:
        with self._lock:
            rows = [row for row in self._rows.values() if row.tenant_id == tenant_id]
        return sorted(rows, key=lambda row: (row.created_at, str(row.id)))

    def get_item(self, tenant_id: UUID, item_id: UUID) -> {{AppTitle}}Item | None:
        with self._lock:
            row = self._rows.get(item_id)
        if row is None or row.tenant_id != tenant_id:
            return None
        return row

    def create_item(self, tenant_id: UUID, data: {{AppTitle}}ItemCreate) -> {{AppTitle}}Item:
        item = {{AppTitle}}Item(
            id=uuid4(), tenant_id=tenant_id, name=data.name, created_at=self._clock()
        )
        with self._lock:
            self._rows[item.id] = item
        return item
