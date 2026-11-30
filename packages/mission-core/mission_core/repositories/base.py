"""Small repository base for tenant/app scoped mission entities."""

from __future__ import annotations

from uuid import UUID

from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine


class MissionRepository:
    def __init__(self, engine: Engine, tenant_id: UUID, app_id: str) -> None:
        self.engine = engine
        self.tenant_id = tenant_id
        self.app_id = app_id

    def session(self) -> object:
        return scoped_transaction(self.engine, self.tenant_id, self.app_id)
