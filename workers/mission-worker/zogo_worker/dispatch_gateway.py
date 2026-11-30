"""Dispatch access for the poll loop (R6, R7).

``DispatchRepository`` works on one session. The gateway opens one transaction per call, so the
poll loop and the heartbeat thread never share a session. Discovery (``due``) sets only
``zogo.app_id``: ``platform.due_missions`` is SECURITY DEFINER, filters by that app and returns the
tenant of each due dispatch. Every later call (claim, heartbeat, release) is scoped to that tenant
and app, so no tenant list is configured anywhere.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from mission_core.repositories.dispatch import DispatchClaim, DispatchRepository, DueDispatch
from platform_core.db import AppEngines
from platform_core.db.transaction import app_transaction, scoped_transaction


class DispatchGateway(Protocol):
    def due(self, app_id: str, limit: int) -> list[DueDispatch]: ...

    def claim(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, lease_seconds: int
    ) -> DispatchClaim | None: ...

    def heartbeat(
        self,
        tenant_id: UUID,
        app_id: str,
        dispatch_id: UUID,
        owner: str,
        epoch: int,
        lease_seconds: int,
    ) -> bool: ...

    def release(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, epoch: int
    ) -> bool: ...


class SqlDispatchGateway:
    """``DispatchGateway`` over the per-app engines (one short transaction per call)."""

    def __init__(self, engines: AppEngines) -> None:
        self._engines = engines

    def due(self, app_id: str, limit: int) -> list[DueDispatch]:
        with app_transaction(self._engines.for_app(app_id), app_id) as session:
            return DispatchRepository(session).discover_due(limit)

    def claim(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, lease_seconds: int
    ) -> DispatchClaim | None:
        with scoped_transaction(self._engines.for_app(app_id), tenant_id, app_id) as session:
            return DispatchRepository(session).claim(dispatch_id, owner, lease_seconds)

    def heartbeat(
        self,
        tenant_id: UUID,
        app_id: str,
        dispatch_id: UUID,
        owner: str,
        epoch: int,
        lease_seconds: int,
    ) -> bool:
        with scoped_transaction(self._engines.for_app(app_id), tenant_id, app_id) as session:
            return DispatchRepository(session).heartbeat(dispatch_id, owner, epoch, lease_seconds)

    def release(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, epoch: int
    ) -> bool:
        with scoped_transaction(self._engines.for_app(app_id), tenant_id, app_id) as session:
            return DispatchRepository(session).release(dispatch_id, owner, epoch)
