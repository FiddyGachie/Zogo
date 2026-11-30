"""Tenant-scoped unit of work (Requirements 7.2, 7.3, 16.2).

The worker takes tenant context from the persisted work row, never from a message payload
(R16.4). A ``WorkUnit`` is built from that row. Each unit runs in exactly one transaction on the
engine of the owning app (its application role), and ``tenant_transaction`` sets the tenant
setting as the first statement with ``set_config(..., true)``. The setting ends with the
transaction, so it cannot leak to the next unit on a pooled connection.

No queue, claim or lease logic is here. The mission spec adds it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from platform_core.db import AppEngines
from platform_core.db.transaction import tenant_transaction
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class WorkUnit:
    """Identity of one unit of work, read from the persisted work row."""

    tenant_id: UUID
    app_id: str


@contextmanager
def unit_of_work(engines: AppEngines, unit: WorkUnit) -> Iterator[Session]:
    """Open the tenant-scoped transaction for ``unit`` on its app's engine.

    Raises ``UnknownAppError`` for an app with no engine, before any connection is made.
    """
    engine = engines.for_app(unit.app_id)
    with tenant_transaction(engine, unit) as session:
        yield session
