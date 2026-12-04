"""Pure rules for unresolved action intents and reconciliation (Requirement 14).

Nothing here touches a database, a clock or a provider. The service layer applies the results.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum

from mission_core.domain.models import IntentStatus, MissionState, TaskStatus, Trigger

UNRESOLVED_REASON = "unresolved_action"
_RETRY_SUFFIX = re.compile(r"^(?P<base>.+):r(?P<n>[1-9][0-9]*)$")


class ReconcileAction(StrEnum):
    RESUME = "resume"
    CONFIRM_APPLIED = "confirm_applied"
    MARK_FAILED = "mark_failed"
    CANCEL = "cancel"


class UnresolvedEvent(StrEnum):
    """What happened while an Action_Intent was in flight (R14.2)."""

    LEASE_EXPIRED = "lease_expired"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    SERVER_ERROR = "server_error"


def is_unresolved_intent(status: str, has_receipt: bool, has_postcondition_read: bool) -> bool:
    """R14.1: ``intended``, no Action_Receipt and no recorded Postcondition_Read."""

    return status == IntentStatus.INTENDED.value and not has_receipt and not has_postcondition_read


def is_open_intent(status: str) -> bool:
    """An intent that still blocks M7, M8 and M13: ``intended`` or already marked ``unresolved``."""

    return status in {IntentStatus.INTENDED.value, IntentStatus.UNRESOLVED.value}


@dataclass(frozen=True)
class UnresolvedHandling:
    intent_status: IntentStatus
    task_status: TaskStatus
    trigger: Trigger
    mission_state: MissionState
    state_reason: str
    further_provider_calls: int


def unresolved_handling(
    event: UnresolvedEvent,
    intent_status: str,
    has_receipt: bool = False,
    has_postcondition_read: bool = False,
) -> UnresolvedHandling | None:
    """R14.2: the outcome for an intent hit by a lease expiry, timeout, network error or 5xx.

    Returns None when the intent is not an Unresolved_Action_Intent (it has a receipt or a
    postcondition read, so the outcome is known and the resume rules of the runner apply).
    """

    if not isinstance(event, UnresolvedEvent):
        raise ValueError("unknown unresolved event")
    if not is_unresolved_intent(intent_status, has_receipt, has_postcondition_read):
        return None
    return UnresolvedHandling(
        intent_status=IntentStatus.UNRESOLVED,
        task_status=TaskStatus.NEEDS_ATTENTION,
        trigger=Trigger.OUTCOME_UNKNOWN,
        mission_state=MissionState.NEEDS_ATTENTION,
        state_reason=UNRESOLVED_REASON,
        further_provider_calls=0,
    )


def may_retry_automatically(idempotent_safe: bool, intent_statuses: tuple[str, ...]) -> bool:
    """R14.3: only an Idempotent_Safe task whose every intent is ``confirmed_not_applied``."""

    return idempotent_safe and all(
        status == IntentStatus.CONFIRMED_NOT_APPLIED.value for status in intent_statuses
    )


def retry_key(base_key: str, retry: int) -> str:
    """``base`` for retry 0 and ``base:r{n}`` after the n-th reconciliation (R14.6)."""

    if retry < 0:
        raise ValueError("retry must not be negative")
    base = split_retry_key(base_key)[0]
    return base if retry == 0 else f"{base}:r{retry}"


def split_retry_key(key: str) -> tuple[str, int]:
    match = _RETRY_SUFFIX.match(key)
    if match is None:
        return key, 0
    return match.group("base"), int(match.group("n"))


def state_digest(value: object) -> str:
    """SHA-256 of a state document. The same function labels evidence and compares it."""

    data = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
