"""Polling dispatch repository interface."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class DispatchClaim:
    dispatch_id: str
    mission_id: str
    tenant_id: str
    app_id: str
    lease_epoch: int
    lease_owner: str
    lease_expires_at: datetime | None


@dataclass(frozen=True)
class DueDispatch:
    """One due Dispatch_Record as ``platform.due_missions`` returns it, tenant included."""

    dispatch_id: str
    mission_id: str
    tenant_id: str


class DispatchRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def claim(self, dispatch_id: UUID, owner: str, lease_seconds: int) -> DispatchClaim | None:
        row = self.session.execute(
            text(
                "SELECT dispatch_id, mission_id, tenant_id, app_id, lease_epoch, "
                "lease_owner, lease_expires_at "
                "FROM platform.mission_dispatch "
                "WHERE dispatch_id = :dispatch_id"
            ),
            {"dispatch_id": dispatch_id},
        ).first()
        if row is None:
            return None
        claimed = self.session.execute(
            text(
                "SELECT dispatch_id, mission_id, tenant_id, lease_epoch "
                "FROM platform.claim_dispatch(:dispatch_id, :owner, :lease_seconds)"
            ),
            {
                "dispatch_id": dispatch_id,
                "owner": owner,
                "lease_seconds": lease_seconds,
            },
        ).first()
        if claimed is None:
            return None
        current = self.session.execute(
            text(
                "SELECT dispatch_id, mission_id, tenant_id, app_id, lease_epoch, "
                "lease_owner, lease_expires_at "
                "FROM platform.mission_dispatch WHERE dispatch_id = :dispatch_id"
            ),
            {"dispatch_id": dispatch_id},
        ).one()
        return DispatchClaim(
            dispatch_id=str(current[0]),
            mission_id=str(current[1]),
            tenant_id=str(current[2]),
            app_id=str(current[3]),
            lease_epoch=int(current[4]),
            lease_owner=str(current[5]),
            lease_expires_at=current[6],
        )

    def heartbeat(self, dispatch_id: UUID, owner: str, epoch: int, lease_seconds: int) -> bool:
        result = self.session.execute(
            text(
                "UPDATE platform.mission_dispatch "
                "SET lease_expires_at = now() + make_interval(secs => :lease_seconds) "
                "WHERE dispatch_id = :dispatch_id "
                "AND lease_owner = :owner AND lease_epoch = :epoch"
            ),
            {
                "dispatch_id": dispatch_id,
                "owner": owner,
                "lease_seconds": lease_seconds,
                "epoch": epoch,
            },
        )
        rowcount = getattr(result, "rowcount", 0)
        return int(rowcount) == 1

    def release(self, dispatch_id: UUID, owner: str, epoch: int) -> bool:
        result = self.session.execute(
            text(
                "UPDATE platform.mission_dispatch "
                "SET lease_owner = NULL, lease_expires_at = NULL "
                "WHERE dispatch_id = :dispatch_id "
                "AND lease_owner = :owner AND lease_epoch = :epoch"
            ),
            {"dispatch_id": dispatch_id, "owner": owner, "epoch": epoch},
        )
        rowcount = getattr(result, "rowcount", 0)
        return int(rowcount) == 1

    def discover_due(self, limit: int = 100) -> list[DueDispatch]:
        """Due dispatches of the session's app, with their tenants, in creation order.

        Needs only ``zogo.app_id``: the function is SECURITY DEFINER and filters by app.
        """

        rows = self.session.execute(
            text("SELECT dispatch_id, mission_id, tenant_id FROM platform.due_missions(:limit)"),
            {"limit": limit},
        ).all()
        return [DueDispatch(str(r[0]), str(r[1]), str(r[2])) for r in rows]

    def due_missions(self, limit: int = 100) -> list[DispatchClaim]:
        rows = self.session.execute(
            text("SELECT dispatch_id, mission_id FROM platform.due_missions(:limit)"),
            {"limit": limit},
        ).all()
        claims: list[DispatchClaim] = []
        for row in rows:
            detail = self.session.execute(
                text(
                    "SELECT dispatch_id, mission_id, tenant_id, app_id, lease_epoch, "
                    "lease_owner, lease_expires_at "
                    "FROM platform.mission_dispatch WHERE dispatch_id = :dispatch_id"
                ),
                {"dispatch_id": row[0]},
            )
            current = detail.one_or_none()
            if current is not None:
                claims.append(
                    DispatchClaim(
                        dispatch_id=str(current[0]),
                        mission_id=str(current[1]),
                        tenant_id=str(current[2]),
                        app_id=str(current[3]),
                        lease_epoch=int(current[4]),
                        lease_owner=str(current[5]) if current[5] is not None else "",
                        lease_expires_at=current[6],
                    )
                )
        return claims
