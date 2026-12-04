"""Pure reconciliation and cancellation decisions (Requirements 14 and 15)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from mission_core.domain.identity import IdentityKey, same_identity
from mission_core.domain.models import EvidenceLabel
from mission_core.domain.reconcile import ReconcileAction, state_digest
from mission_core.services.action_executor import IntentRecord

RECONCILE_ROLES = frozenset({"admin", "owner"})
HOOK_FAILED_REASON = "terminal_hook_failed"

GuardOutcome = Literal[
    "ok",
    "forbidden",
    "mission_not_in_needs_attention",
    "reconcile_action_not_applicable",
    "reconciliation_evidence_required",
]


@dataclass(frozen=True)
class EvidenceFact:
    """An Evidence_Item of this tenant, app and mission as ``reconcile_guard`` sees it."""

    evidence_id: UUID
    label: str
    provenance: Mapping[str, object]


def evidence_shows_effect(
    action: ReconcileAction, fact: EvidenceFact, intent: IntentRecord
) -> bool:
    """The observed Postcondition_Read is linked to the intent by id and compared by digest.

    ``observed_sha256`` must equal the digest of the intent's expected state for
    ``confirm_applied`` and must differ from it for ``resume``. A label alone never decides.
    """

    if fact.label != EvidenceLabel.OBSERVED.value:
        return False
    if fact.provenance.get("intent_id") != str(intent.intent_id):
        return False
    observed = fact.provenance.get("observed_sha256")
    if not isinstance(observed, str) or not observed:
        return False
    matches_expected = observed == state_digest(intent.expected_state or {})
    return matches_expected if action is ReconcileAction.CONFIRM_APPLIED else not matches_expected


def _evidence_ok(
    action: ReconcileAction,
    evidence_ids: Sequence[UUID],
    evidence: Sequence[EvidenceFact],
    intents: Sequence[IntentRecord],
) -> bool:
    if not evidence_ids:
        return False
    found = {fact.evidence_id: fact for fact in evidence}
    if any(evidence_id not in found for evidence_id in evidence_ids):
        return False  # not in this tenant, app and mission
    if any(
        found[evidence_id].label != EvidenceLabel.OBSERVED.value for evidence_id in evidence_ids
    ):
        return False
    return all(
        any(
            evidence_shows_effect(action, found[evidence_id], intent)
            for evidence_id in evidence_ids
        )
        for intent in intents
    )


def reconcile_guard(
    action: ReconcileAction,
    evidence_ids: Sequence[UUID],
    evidence: Sequence[EvidenceFact],
    mission_state: str,
    state_reason: str,
    task_count: int,
    intents: Sequence[IntentRecord],
    role: str | None,
) -> GuardOutcome:
    """Outcomes in check order (R14.5 to R14.10, R14.13)."""

    if role not in RECONCILE_ROLES:
        return "forbidden"
    if mission_state != "needs_attention":
        return "mission_not_in_needs_attention"
    needs_evidence = action in {ReconcileAction.RESUME, ReconcileAction.CONFIRM_APPLIED}
    if state_reason == HOOK_FAILED_REASON:
        if action is ReconcileAction.CONFIRM_APPLIED:
            return "reconcile_action_not_applicable"
        if action is ReconcileAction.RESUME:
            return "ok" if task_count > 0 else "reconcile_action_not_applicable"
        return "ok"
    if needs_evidence:
        if not intents:
            return "reconcile_action_not_applicable"  # nothing unresolved to resume or confirm
        if not _evidence_ok(action, evidence_ids, evidence, intents):
            return "reconciliation_evidence_required"
    return "ok"


CANCEL_ANY_ROLES = frozenset({"admin", "owner"})
TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled"})

CancelOutcome = Literal[
    "forbidden",
    "mission_terminal",
    "reconciliation_required",
    "cancelled",
    "accepted",
]


def cancel_decision(
    role: str | None,
    requester: IdentityKey,
    mission_actor: IdentityKey,
    mission_state: str,
    cancel_requested: bool,
    has_open_intent: bool,
) -> CancelOutcome:
    """Outcome of a cancel request in check order (R15.1, R15.2, R15.7 to R15.10).

    ``cancelled`` means HTTP 200 with M13 applied now. ``accepted`` means HTTP 202: either an
    action is in flight, or the request repeats an earlier one. A ``member`` may cancel only a
    Mission whose actor has the same Identity_Key (issuer and subject). A ``viewer`` and a
    caller without a membership never may.
    """

    if role not in CANCEL_ANY_ROLES and not (
        role == "member" and same_identity(requester, mission_actor)
    ):
        return "forbidden"
    if mission_state in TERMINAL_STATES:
        return "mission_terminal"
    if mission_state == "needs_attention":
        return "reconciliation_required"
    if cancel_requested or has_open_intent:
        return "accepted"
    return "cancelled"
