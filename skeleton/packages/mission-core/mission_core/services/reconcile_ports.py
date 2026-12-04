"""Value objects and the transaction port of ``MissionService.reconcile`` (Requirement 14).

The service holds no SQL. The caller binds ``ReconcileTx`` to one tenant- and app-scoped
transaction (``mission_core.repositories.reconcile_tx.SqlReconcileTx``). A raised exception rolls
that transaction back.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import IntentStatus, MissionState
from mission_core.domain.reconcile import ReconcileAction
from mission_core.services.action_executor import IntentRecord
from mission_core.services.reconcile_cancel import EvidenceFact
from mission_core.services.terminal_hooks import VerificationSummary

ReconcileErrorCode = Literal[
    "not_found",
    "validation_error",
    "forbidden",
    "mission_not_in_needs_attention",
    "reconcile_action_not_applicable",
    "reconciliation_evidence_required",
    "internal_error",
]

MAX_RATIONALE_CHARS = 1000
MAX_EVIDENCE_IDS = 50


class ReconcileError(Exception):
    """A refused reconciliation. ``code`` is the stable ``error.code`` value."""

    def __init__(self, code: ReconcileErrorCode) -> None:
        super().__init__(code)
        self.code: ReconcileErrorCode = code


@dataclass(frozen=True)
class ReconcileCommand:
    action: ReconcileAction
    rationale: str
    evidence_ids: tuple[UUID, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ReconcileActor:
    """Server-derived caller. The role is read again from the membership of this Identity_Key."""

    identity: IdentityKey
    correlation_id: str


@dataclass(frozen=True)
class ReconcileMission:
    mission_id: UUID
    tenant_id: UUID
    app_id: str
    mission_type: str
    state: MissionState
    state_reason: str
    task_count: int


@dataclass(frozen=True)
class ReconcileResult:
    mission_id: UUID
    state: MissionState
    state_reason: str
    intent_ids: tuple[UUID, ...]
    retry_keys: tuple[str, ...] = ()


class ReconcileTx(Protocol):
    """Everything ``reconcile`` needs, bound to one scoped transaction."""

    def load_mission(self, mission_id: UUID) -> ReconcileMission | None:
        """Read the mission in this tenant and app, locked ``FOR UPDATE``."""
        ...

    def membership_role(self, issuer: str, subject: str) -> str | None: ...

    def open_intents(self, mission_id: UUID) -> list[IntentRecord]:
        """Intents with status ``intended`` or ``unresolved``."""
        ...

    def evidence(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> list[EvidenceFact]:
        """Only the rows that exist in this tenant, app and mission."""
        ...

    def finish_intent(self, intent_id: UUID, status: IntentStatus) -> bool:
        """From ``intended`` or ``unresolved`` only. False when no row changed."""
        ...

    def set_task_status(self, task_id: UUID, status: str) -> None: ...

    def set_task_retry(self, task_id: UUID, retry: int) -> None: ...

    def cancel_open_tasks(self, mission_id: UUID) -> int:
        """``pending``, ``awaiting_approval`` and ``needs_attention`` tasks become ``cancelled``."""
        ...

    def withdraw_pending_approvals(self, mission_id: UUID) -> int: ...

    def reset_terminal_hook_failures(self, mission_id: UUID) -> None: ...

    def set_mission_state(
        self, mission_id: UUID, expected: MissionState, new: MissionState, reason: str
    ) -> None:
        """Conditional on ``expected``. Raises ``MissionVersionConflict`` when not applied."""
        ...

    def stored_state(self, mission_id: UUID) -> MissionState: ...

    def verification_summary(self, mission_id: UUID) -> VerificationSummary: ...

    def append_event(
        self,
        mission_id: UUID,
        event_type: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None: ...

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: ReconcileActor,
    ) -> None: ...

    def record_terminal_hook_failure(
        self, mission_id: UUID, hook_name: str, actor: ReconcileActor
    ) -> None:
        """Increment the counter and write the event and audit row. Applies no M20 (R26.11)."""
        ...
