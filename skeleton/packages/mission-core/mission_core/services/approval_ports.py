"""Route-facing port for approval decisions (Requirement 12).

The API binds an ``ApprovalDecider`` on ``app.state.approval_decider``. The SQL binding lives in
``mission_core.repositories.approval_tx.SqlApprovalDecider`` so route modules import no SQL.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from mission_core.services.approval_service import ApprovalActor, DecisionCode, DecisionResult


@dataclass(frozen=True)
class ApprovalDecisionOutcome:
    """The service result plus the decision time the transaction used (``decided_at``)."""

    result: DecisionResult
    decided_at: datetime

    @property
    def code(self) -> DecisionCode:
        return self.result.code


class ApprovalDecider(Protocol):
    """Decides one approval in one scoped transaction that always commits (R12.9)."""

    def decide(
        self,
        tenant_id: UUID,
        app_id: str,
        actor: ApprovalActor,
        approval_id: UUID,
        decision: Literal["approve", "deny"],
        rationale: str,
    ) -> ApprovalDecisionOutcome: ...
