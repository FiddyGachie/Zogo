"""Closed set of ``platform.mission.state_reason`` values.

Revision ID: mission_engine_0004
Revises: mission_engine_0003

``design.md`` (Data model, ``mission``) defines ``state_reason`` as a closed set, and
``mission_engine_0001`` created the column without the CHECK. This revision adds it.

The list is the design list plus ``approval_requested`` and ``approval_approved``, which
``ApprovalService`` writes on M4 and M5 (``approval_service.py``). Every other value that the code
writes is in the design list: ``none``, ``plan_invalid``, ``deadline_exceeded``,
``budget_exceeded``, ``task_failed``, ``policy_denied_at_execution``, ``approval_denied``,
``approval_expired``, ``verification_failed``, ``verification_incomplete``, ``unresolved_action``,
``cancelled_by_user``, ``cancel_with_unresolved_action``, ``reconciled_failed``,
``reconciled_cancelled``, ``terminal_hook_failed`` and ``succeeded``.

The constraint is added NOT VALID (short lock, no table scan), then validated. The upgrade is
idempotent: a constraint that already exists is left alone. The downgrade drops it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "mission_engine_0004"
down_revision: str | None = "mission_engine_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "mission_state_reason_check"

STATE_REASONS: tuple[str, ...] = (
    "none",
    "plan_invalid",
    "deadline_exceeded",
    "budget_exceeded",
    "task_failed",
    "policy_denied_at_execution",
    "approval_requested",
    "approval_approved",
    "approval_denied",
    "approval_expired",
    "verification_failed",
    "verification_incomplete",
    "unresolved_action",
    "cancelled_by_user",
    "cancel_with_unresolved_action",
    "reconciled_failed",
    "reconciled_cancelled",
    "terminal_hook_failed",
    "succeeded",
)

_ADD_NOT_VALID = f"""
DO $zogo$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'platform.mission'::regclass AND conname = '{CONSTRAINT}'
  ) THEN
    ALTER TABLE platform.mission ADD CONSTRAINT {CONSTRAINT}
      CHECK (state_reason IN ({", ".join(f"'{reason}'" for reason in STATE_REASONS)})) NOT VALID;
  END IF;
END
$zogo$
"""  # noqa: S608 (constants only: a fixed name and the reason tuple above)


def upgrade() -> None:
    op.execute(sa.text(_ADD_NOT_VALID))
    op.execute(sa.text(f"ALTER TABLE platform.mission VALIDATE CONSTRAINT {CONSTRAINT}"))


def downgrade() -> None:
    op.execute(sa.text(f"ALTER TABLE platform.mission DROP CONSTRAINT IF EXISTS {CONSTRAINT}"))
