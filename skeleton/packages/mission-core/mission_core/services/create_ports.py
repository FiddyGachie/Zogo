"""Value objects and the transaction port of ``MissionService.create`` (Requirements 1 and 2).

The service holds no SQL. The caller binds ``CreateTx`` to one tenant- and app-scoped
transaction (``mission_core.repositories.create_tx.SqlCreateTx``). Every write of a creation goes
through that one transaction, so a raised exception leaves zero rows (R1.5). Tenant and app come
from the server-side Request_Context, never from the request body.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import MissionState
from mission_core.services.verification_engine import RuleSpec

CreateErrorCode = Literal[
    "validation_error",
    "forbidden",
    "invalid_mission_type",
    "idempotency_key_conflict",
    "mission_quota_exceeded",
]

CREATE_ROLES = frozenset({"member", "admin", "owner"})
IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
MAX_OBJECTIVE_CHARS = 2000
DEFAULT_MAX_ACTIVE_MISSIONS = 20


class CreateError(ValueError):
    """A refused creation. ``code`` is the stable ``error.code`` value and the message."""

    def __init__(self, code: CreateErrorCode) -> None:
        super().__init__(code)
        self.code: CreateErrorCode = code


@dataclass(frozen=True)
class NewTask:
    """An initial Task. ``depends_on`` holds names of other tasks in the same command."""

    name: str
    tool_name: str
    tool_version: str
    idempotent_safe: bool = False
    input_ref: str | None = None
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreateActor:
    """Server-derived caller. The role is read again from the membership of the Identity_Key."""

    identity: IdentityKey
    correlation_id: str


@dataclass(frozen=True)
class CreateCommand:
    mission_id: UUID
    app_id: str
    mission_type: str
    objective: str
    request_hash: str
    idempotency_key: str
    deadline_seconds: int
    max_active_missions: int = DEFAULT_MAX_ACTIVE_MISSIONS
    tasks: tuple[NewTask, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class StoredMission:
    mission_id: UUID
    mission_type: str
    app_id: str
    state: MissionState
    version: int
    request_hash: str
    correlation_id: str
    created_at: datetime
    deadline_at: datetime


@dataclass(frozen=True)
class CreateResult:
    """``replay`` is True for HTTP 200 with ``Idempotent-Replay: true``, False for 201."""

    mission: StoredMission
    replay: bool


class CreateTx(Protocol):
    tenant_id: UUID
    app_id: str

    def membership_role(self, issuer: str, subject: str) -> str | None: ...

    def find_by_key(self, idempotency_key: str) -> StoredMission | None:
        """The Mission of this tenant and app for the key, or None."""
        ...

    def lock_and_count_active(self) -> int:
        """Take the transaction-level lock of tenant and app, then count non-terminal Missions."""
        ...

    def insert_mission(
        self, cmd: CreateCommand, actor: CreateActor, correlation_id: str
    ) -> StoredMission | None:
        """Insert ``queued`` with ON CONFLICT DO NOTHING on the idempotency key.

        Returns None when the key already exists (a replay, possibly lost to a concurrent insert).
        """
        ...

    def snapshot_rules(self, mission_id: UUID, rules: tuple[RuleSpec, ...]) -> None: ...

    def insert_tasks(
        self, mission_id: UUID, correlation_id: str, tasks: tuple[NewTask, ...]
    ) -> None: ...

    def insert_idempotency(self, cmd: CreateCommand) -> None: ...

    def insert_dispatch(self, mission_id: UUID) -> None: ...

    def append_event(
        self, mission_id: UUID, event_type: str, payload: dict[str, object], actor: CreateActor
    ) -> None: ...

    def record_audit(
        self,
        mission_id: UUID,
        action: str,
        target_id: str,
        payload: dict[str, object],
        actor: CreateActor,
    ) -> None: ...
