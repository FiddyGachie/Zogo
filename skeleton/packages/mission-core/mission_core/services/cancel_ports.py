"""Value objects and the transaction port of ``MissionService.cancel`` (Requirement 15).

The service holds no SQL. The caller binds ``CancelTx`` to one tenant- and app-scoped
transaction (``mission_core.repositories.reconcile_tx.SqlCancelTx``). A raised exception rolls
that transaction back.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from mission_core.domain.models import MissionState
from mission_core.services.reconcile_ports import ReconcileActor, ReconcileMission, ReconcileTx

CancelErrorCode = Literal[
    "not_found",
    "validation_error",
    "forbidden",
    "mission_terminal",
    "reconciliation_required",
    "internal_error",
]

MAX_CANCEL_REASON_CHARS = 500

CancelActor = ReconcileActor


class CancelError(Exception):
    """A refused cancellation. ``code`` is the stable ``error.code`` value."""

    def __init__(self, code: CancelErrorCode) -> None:
        super().__init__(code)
        self.code: CancelErrorCode = code


@dataclass(frozen=True)
class CancelCommand:
    reason: str | None = None


@dataclass(frozen=True)
class CancelMission(ReconcileMission):
    actor_issuer: str
    actor_subject: str
    cancel_requested: bool


@dataclass(frozen=True)
class CancelResult:
    """``completed`` is True for HTTP 200 (M13 applied), False for HTTP 202."""

    mission_id: UUID
    state: MissionState
    cancel_requested: bool
    completed: bool


class CancelTx(ReconcileTx, Protocol):
    """``ReconcileTx`` plus the two reads and writes only cancellation needs."""

    def load_cancel_mission(self, mission_id: UUID) -> CancelMission | None:
        """Read the mission in this tenant and app, locked ``FOR UPDATE``."""
        ...

    def mark_cancel_requested(self, mission_id: UUID) -> None:
        """Set ``cancel_requested_at`` to now when it is null. A repeat changes nothing."""
        ...


__all__ = [
    "MAX_CANCEL_REASON_CHARS",
    "CancelActor",
    "CancelCommand",
    "CancelError",
    "CancelErrorCode",
    "CancelMission",
    "CancelResult",
    "CancelTx",
    "ReconcileActor",
]
