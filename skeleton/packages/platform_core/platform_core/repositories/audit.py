"""``AuditService``: one audit row per change, in the same transaction (Requirement 5.12).

The service uses the session that carries the change. It never opens or commits a transaction.
If the audit insert raises, the exception propagates, the caller's ``tenant_transaction`` rolls
back, and the change is not persisted. The row records the actor subject, tenant, action, target
identifier, UTC timestamp and Correlation_ID, all taken from the server-derived Request_Context.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from platform_core.repositories.platform import AuditEventRecord, AuditRepository
from platform_core.request_context import RequestContext

MAX_TARGET_LENGTH: Final = 256
_ACTION_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_.]{2,63}$")


class AuditAction(StrEnum):
    """Audited changes named by Requirement 5.12."""

    MEMBERSHIP_CREATED = "membership.created"
    MEMBERSHIP_ROLE_CHANGED = "membership.role_changed"
    MEMBERSHIP_DELETED = "membership.deleted"
    APP_INSTALLED = "app_installation.installed"
    APP_UNINSTALLED = "app_installation.uninstalled"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AuditService:
    """Writes audit rows through the session of the surrounding change."""

    def __init__(self, session: Session, *, clock: Callable[[], datetime] = _utc_now) -> None:
        self._session = session
        self._clock = clock

    def record(self, ctx: RequestContext, action: str, target: str | UUID) -> AuditEventRecord:
        """Insert one audit row for ``ctx`` and return it. Raises ``ValueError`` on bad input."""
        action_text = str(action)
        if not _ACTION_PATTERN.fullmatch(action_text):
            raise ValueError("invalid audit action")
        target_text = str(target)
        if not 1 <= len(target_text) <= MAX_TARGET_LENGTH:
            raise ValueError("invalid audit target")
        occurred_at = self._clock()
        if occurred_at.tzinfo is None or occurred_at.utcoffset() != UTC.utcoffset(None):
            raise ValueError("audit timestamp must be UTC")
        event = AuditEventRecord(
            id=uuid4(),
            tenant_id=ctx.tenant_id,
            actor_subject=ctx.subject,
            action=action_text,
            target_id=target_text,
            correlation_id=ctx.correlation_id,
            occurred_at=occurred_at,
        )
        return AuditRepository(ctx, self._session).add(event)
