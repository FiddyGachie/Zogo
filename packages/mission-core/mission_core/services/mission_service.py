"""Mission state application and creation orchestration."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from uuid import UUID

from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    IntentStatus,
    MissionState,
    MissionVersionConflict,
    ScopeViolationError,
    TaskStatus,
    Trigger,
)
from mission_core.domain.reconcile import ReconcileAction, retry_key, split_retry_key
from mission_core.domain.transitions import GuardInputs, transition
from mission_core.services.action_executor import IntentRecord
from mission_core.services.cancel_ports import (
    MAX_CANCEL_REASON_CHARS,
    CancelActor,
    CancelCommand,
    CancelError,
    CancelResult,
    CancelTx,
)
from mission_core.services.create_ports import (
    CORRELATION_ID_PATTERN,
    CREATE_ROLES,
    IDEMPOTENCY_KEY_PATTERN,
    MAX_OBJECTIVE_CHARS,
    CreateActor,
    CreateCommand,
    CreateError,
    CreateResult,
    CreateTx,
    StoredMission,
)
from mission_core.services.reconcile_cancel import (
    HOOK_FAILED_REASON,
    cancel_decision,
    reconcile_guard,
)
from mission_core.services.reconcile_ports import (
    MAX_EVIDENCE_IDS,
    MAX_RATIONALE_CHARS,
    ReconcileActor,
    ReconcileCommand,
    ReconcileError,
    ReconcileMission,
    ReconcileResult,
    ReconcileTx,
)
from mission_core.services.required_rules import RuleRegistry
from mission_core.services.terminal_hooks import TerminalContext, hooks_for

_RECONCILE_TRIGGERS: dict[ReconcileAction, tuple[Trigger, str]] = {
    ReconcileAction.RESUME: (Trigger.RECONCILE_RESUME, "none"),
    ReconcileAction.CONFIRM_APPLIED: (Trigger.RECONCILE_CONFIRM_APPLIED, "none"),
    ReconcileAction.MARK_FAILED: (Trigger.RECONCILE_MARK_FAILED, "reconciled_failed"),
    ReconcileAction.CANCEL: (Trigger.RECONCILE_CANCEL, "reconciled_cancelled"),
}
_TRANSITION_IDS: dict[ReconcileAction, str] = {
    ReconcileAction.RESUME: "M14",
    ReconcileAction.CONFIRM_APPLIED: "M15",
    ReconcileAction.MARK_FAILED: "M16",
    ReconcileAction.CANCEL: "M17",
}


class _HookRolledBack(Exception):
    """A terminal hook failed or moved the state; the reconcile transaction must roll back."""

    def __init__(self, hook_name: str) -> None:
        super().__init__(hook_name)
        self.hook_name = hook_name


@dataclass(frozen=True)
class MissionRecord:
    mission_id: UUID
    state: MissionState
    version: int
    request_hash: str
    terminal_hook_failures: int = 0


class MissionService:
    terminal_hook_failures: int = 0

    def __init__(self, terminal_hook_max_attempts: int = 3) -> None:
        """``terminal_hook_max_attempts`` is ``ZOGO_TERMINAL_HOOK_MAX_ATTEMPTS`` (R26.10)."""

        if terminal_hook_max_attempts < 1:
            raise ValueError("terminal_hook_max_attempts must be at least 1")
        self.terminal_hook_max_attempts = terminal_hook_max_attempts

    def apply_transition(
        self,
        mission: MissionRecord,
        trigger: Trigger,
        guards: GuardInputs,
    ) -> MissionRecord:
        if trigger is Trigger.TERMINAL_HOOK_FAILED:  # M20 guard comes from the record and setting
            guards = replace(
                guards,
                terminal_hook_failures=mission.terminal_hook_failures,
                terminal_hook_max_attempts=self.terminal_hook_max_attempts,
            )
        next_state = transition(mission.state, trigger, guards)
        return MissionRecord(
            mission_id=mission.mission_id,
            state=next_state,
            version=mission.version + 1,
            request_hash=mission.request_hash,
            terminal_hook_failures=mission.terminal_hook_failures,
        )

    def record_terminal_hook_failure(
        self,
        mission: MissionRecord,
        max_attempts: int | None = None,
    ) -> MissionRecord:
        if max_attempts is None:
            max_attempts = self.terminal_hook_max_attempts
        failures = getattr(mission, "terminal_hook_failures", 0) + 1
        if failures >= max_attempts:
            return MissionRecord(
                mission_id=mission.mission_id,
                state=MissionState.NEEDS_ATTENTION,
                version=mission.version + 1,
                request_hash=mission.request_hash,
                terminal_hook_failures=failures,
            )
        return MissionRecord(
            mission_id=mission.mission_id,
            state=mission.state,
            version=mission.version,
            request_hash=mission.request_hash,
            terminal_hook_failures=failures,
        )

    def reconcile(
        self,
        open_tx: Callable[[], AbstractContextManager[ReconcileTx]],
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult:
        """Apply M14 to M17 for a mission in ``needs_attention`` (R14.5 to R14.13).

        ``open_tx`` opens one scoped transaction per call. The decision and every write share the
        first transaction, so a refusal or an error leaves nothing behind. A terminal hook failure
        in M16 or M17 rolls that transaction back, then a second transaction records the failure
        and the caller sees ``internal_error`` (R26.9, R26.11). The role comes from the membership
        of the Identity_Key, never from the request.
        """

        if not 1 <= len(cmd.rationale) <= MAX_RATIONALE_CHARS:
            raise ReconcileError("validation_error")
        if len(cmd.evidence_ids) > MAX_EVIDENCE_IDS:
            raise ReconcileError("validation_error")
        try:
            with open_tx() as tx:
                return self._reconcile_in(tx, actor, mission_id, cmd)
        except _HookRolledBack as failure:
            with open_tx() as tx:
                tx.record_terminal_hook_failure(mission_id, failure.hook_name, actor)
            raise ReconcileError("internal_error") from failure

    def _reconcile_in(
        self,
        tx: ReconcileTx,
        actor: ReconcileActor,
        mission_id: UUID,
        cmd: ReconcileCommand,
    ) -> ReconcileResult:
        mission = tx.load_mission(mission_id)
        if mission is None:
            raise ReconcileError("not_found")
        role = tx.membership_role(actor.identity.issuer, actor.identity.subject)
        intents = tx.open_intents(mission_id)
        evidence = tx.evidence(mission_id, cmd.evidence_ids)
        outcome = reconcile_guard(
            cmd.action,
            cmd.evidence_ids,
            evidence,
            mission.state.value,
            mission.state_reason,
            mission.task_count,
            intents,
            role,
        )
        if outcome != "ok":
            raise ReconcileError(outcome)

        hook_failed = mission.state_reason == HOOK_FAILED_REASON
        trigger, reason = _RECONCILE_TRIGGERS[cmd.action]
        target = transition(
            mission.state, trigger, GuardInputs(now=0.0, deadline_at=0.0, reconcile_guard_ok=True)
        )
        retry_keys: list[str] = []
        acted = [] if hook_failed else intents
        if cmd.action is ReconcileAction.RESUME:
            if hook_failed:
                tx.reset_terminal_hook_failures(mission_id)
            for intent in acted:
                self._finish(tx, intent, IntentStatus.CONFIRMED_NOT_APPLIED)
                if intent.task_id is not None:
                    retry = split_retry_key(intent.idempotency_key)[1] + 1
                    tx.set_task_retry(intent.task_id, retry)
                    tx.set_task_status(intent.task_id, TaskStatus.PENDING.value)
                    retry_keys.append(retry_key(intent.idempotency_key, retry))
        elif cmd.action is ReconcileAction.CONFIRM_APPLIED:
            for intent in acted:
                self._finish(tx, intent, IntentStatus.CONFIRMED_APPLIED)
                if intent.task_id is not None:
                    tx.set_task_status(intent.task_id, TaskStatus.SUCCEEDED.value)
        elif cmd.action is ReconcileAction.MARK_FAILED:
            for intent in acted:  # the intent stays unresolved: the outcome is still unknown
                if intent.task_id is not None:
                    tx.set_task_status(intent.task_id, TaskStatus.FAILED.value)
        else:
            tx.cancel_open_tasks(mission_id)
            tx.withdraw_pending_approvals(mission_id)

        tx.set_mission_state(mission_id, mission.state, target, reason)
        intent_ids = [str(intent.intent_id) for intent in acted]
        evidence_ids = [str(evidence_id) for evidence_id in cmd.evidence_ids]
        transition_payload: dict[str, object] = {
            "from": mission.state.value,
            "to": target.value,
            "reason": reason,
            "transition": _TRANSITION_IDS[cmd.action],
        }
        tx.append_event(mission_id, "state_transition", transition_payload, actor)
        record: dict[str, object] = {
            "approver_issuer": actor.identity.issuer,
            "approver_subject": actor.identity.subject,
            "action": cmd.action.value,
            "rationale": cmd.rationale,
            "intent_ids": intent_ids,
            "evidence_ids": evidence_ids,
            "retry_keys": retry_keys,
        }
        tx.append_event(mission_id, "reconciled", record, actor)
        tx.record_audit(mission_id, "reconciled", str(mission_id), record, actor)
        if target in {MissionState.FAILED, MissionState.CANCELLED}:
            self._run_terminal_hooks(tx, mission, target)
        return ReconcileResult(
            mission_id=mission_id,
            state=target,
            state_reason=reason,
            intent_ids=tuple(intent.intent_id for intent in acted),
            retry_keys=tuple(retry_keys),
        )

    def cancel(
        self,
        open_tx: Callable[[], AbstractContextManager[CancelTx]],
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult:
        """Cancel a Mission: 200 with M13, or 202 while an action is in flight (R15).

        The decision and every write share one scoped transaction. The role comes from the
        membership of the Identity_Key and the own-mission rule compares Identity_Keys with
        ``same_identity``, never the request. A terminal hook failure on M13 rolls the
        transaction back, then a second transaction records the failure (R26.9, R26.11).
        """

        if cmd.reason is not None and len(cmd.reason) > MAX_CANCEL_REASON_CHARS:
            raise CancelError("validation_error")
        try:
            with open_tx() as tx:
                return self._cancel_in(tx, actor, mission_id, cmd)
        except _HookRolledBack as failure:
            with open_tx() as tx:
                tx.record_terminal_hook_failure(mission_id, failure.hook_name, actor)
            raise CancelError("internal_error") from failure

    def _cancel_in(
        self,
        tx: CancelTx,
        actor: CancelActor,
        mission_id: UUID,
        cmd: CancelCommand,
    ) -> CancelResult:
        mission = tx.load_cancel_mission(mission_id)
        if mission is None:
            raise CancelError("not_found")
        role = tx.membership_role(actor.identity.issuer, actor.identity.subject)
        outcome = cancel_decision(
            role,
            actor.identity,
            IdentityKey(mission.actor_issuer, mission.actor_subject),
            mission.state.value,
            mission.cancel_requested,
            bool(tx.open_intents(mission_id)),
        )
        if outcome in {"forbidden", "mission_terminal", "reconciliation_required"}:
            raise CancelError(outcome)
        if outcome == "accepted" and mission.cancel_requested:
            return CancelResult(mission_id, mission.state, True, False)  # R15.7: nothing changes

        tx.mark_cancel_requested(mission_id)
        requested: dict[str, object] = {
            "requested_by_issuer": actor.identity.issuer,
            "requested_by_subject": actor.identity.subject,
            "reason": cmd.reason,
            "in_flight": outcome == "accepted",
        }
        tx.append_event(mission_id, "cancel_requested", requested, actor)
        tx.record_audit(mission_id, "cancel_requested", str(mission_id), requested, actor)
        if outcome == "accepted":
            return CancelResult(mission_id, mission.state, True, False)

        target = transition(
            mission.state,
            Trigger.CANCEL_COMPLETE,
            GuardInputs(now=0.0, deadline_at=0.0, cancel_requested=True, unresolved_intents=0),
        )
        tx.cancel_open_tasks(mission_id)
        tx.withdraw_pending_approvals(mission_id)
        tx.set_mission_state(mission_id, mission.state, target, "cancelled_by_user")
        moved: dict[str, object] = {
            "from": mission.state.value,
            "to": target.value,
            "reason": "cancelled_by_user",
            "transition": "M13",
        }
        tx.append_event(mission_id, "state_transition", moved, actor)
        self._run_terminal_hooks(tx, mission, target)
        return CancelResult(mission_id, target, True, True)

    @staticmethod
    def _finish(tx: ReconcileTx, intent: IntentRecord, status: IntentStatus) -> None:
        if not tx.finish_intent(intent.intent_id, status):
            raise MissionVersionConflict("intent changed during reconciliation")

    @staticmethod
    def _run_terminal_hooks(
        tx: ReconcileTx, mission: ReconcileMission, target: MissionState
    ) -> None:
        """M16 and M17 run the registered hooks in this transaction (R26.2, R26.5, R26.8)."""

        context = TerminalContext(
            str(mission.mission_id),
            str(mission.tenant_id),
            mission.app_id,
            mission.mission_type,
            target,
        )
        summary = tx.verification_summary(mission.mission_id)
        for hook in hooks_for(mission.app_id, mission.mission_type):
            try:
                hook(context, summary)
            except Exception as exc:
                raise _HookRolledBack(getattr(hook, "__name__", "terminal_hook")) from exc
        if tx.stored_state(mission.mission_id) is not target:
            raise _HookRolledBack("state_changed_by_hook")

    def create(
        self,
        open_tx: Callable[[], AbstractContextManager[CreateTx]],
        actor: CreateActor,
        cmd: CreateCommand,
        *,
        rule_registry: RuleRegistry,
    ) -> CreateResult:
        """Create a mission, or replay the one stored for the idempotency key (R1, R2).

        ``open_tx`` opens one scoped transaction. The mission, its initial tasks, the
        ``mission_required_rule`` snapshot, the idempotency row, the dispatch row, the
        ``mission_created`` event and the audit event are written in it, so any failure rolls
        back every row (R1.5, R18.13). A replay with the same request hash writes nothing, and a
        different hash is ``idempotency_key_conflict``. The role comes from the membership of the
        Identity_Key, never from the request.
        """

        _validate_create(actor, cmd)
        with open_tx() as tx:
            return self._create_in(tx, actor, cmd, rule_registry)

    def _create_in(
        self,
        tx: CreateTx,
        actor: CreateActor,
        cmd: CreateCommand,
        rule_registry: RuleRegistry,
    ) -> CreateResult:
        if tx.app_id != cmd.app_id:
            raise ScopeViolationError("command app differs from the transaction app")
        role = tx.membership_role(actor.identity.issuer, actor.identity.subject)
        if role not in CREATE_ROLES:
            raise CreateError("forbidden")
        rules = rule_registry.rules_for(cmd.app_id, cmd.mission_type)
        if not any(rule.required for rule in rules):
            raise CreateError("invalid_mission_type")

        existing = tx.find_by_key(cmd.idempotency_key)
        if existing is not None:
            return self._replay(existing, cmd)
        if tx.lock_and_count_active() >= cmd.max_active_missions:
            raise CreateError("mission_quota_exceeded")
        stored = tx.insert_mission(cmd, actor, actor.correlation_id)
        if stored is None:  # a concurrent creation won the unique key between read and insert
            winner = tx.find_by_key(cmd.idempotency_key)
            if winner is None:
                raise MissionVersionConflict("idempotency row vanished during creation")
            return self._replay(winner, cmd)

        tx.snapshot_rules(stored.mission_id, rules)
        tx.insert_tasks(stored.mission_id, stored.correlation_id, cmd.tasks)
        tx.insert_idempotency(cmd)
        tx.insert_dispatch(stored.mission_id)
        payload: dict[str, object] = {
            "mission_type": stored.mission_type,
            "state": stored.state.value,
            "deadline_at": stored.deadline_at.isoformat(),
            "task_count": len(cmd.tasks),
            "required_rule_count": sum(1 for rule in rules if rule.required),
            "request_hash": stored.request_hash,
        }
        tx.append_event(stored.mission_id, "mission_created", payload, actor)
        tx.record_audit(
            stored.mission_id, "mission_created", str(stored.mission_id), payload, actor
        )
        return CreateResult(stored, False)

    @staticmethod
    def _replay(existing: StoredMission, cmd: CreateCommand) -> CreateResult:
        if existing.request_hash != cmd.request_hash:
            raise CreateError("idempotency_key_conflict")
        return CreateResult(existing, True)


def _validate_create(actor: CreateActor, cmd: CreateCommand) -> None:
    if not IDEMPOTENCY_KEY_PATTERN.fullmatch(cmd.idempotency_key):
        raise CreateError("validation_error")
    if not CORRELATION_ID_PATTERN.fullmatch(actor.correlation_id):
        raise CreateError("validation_error")
    if not 1 <= len(cmd.objective) <= MAX_OBJECTIVE_CHARS:
        raise CreateError("validation_error")
    if cmd.deadline_seconds < 1 or cmd.max_active_missions < 1:
        raise CreateError("validation_error")
    names = [task.name for task in cmd.tasks]
    if len(set(names)) != len(names):
        raise CreateError("validation_error")
    for task in cmd.tasks:
        if any(dep not in names or dep == task.name for dep in task.depends_on):
            raise CreateError("validation_error")
