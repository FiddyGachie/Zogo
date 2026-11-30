"""ActionExecutor: the only path to an external write (R13, R12.13/14, R25.6, R27.8, R29.3).

``execute`` is a strict sequence of separately committed steps (design T1 to T6):

* T1 an intent with this idempotency key already exists: return the stored result, no write.
* T2 re-evaluate policy (a new ``policy_decision`` row), re-check the membership of the Identity_Key
  (``actor_issuer``, ``actor_subject``), and for an approval-gated action require an approved,
  unexpired approval whose Action_Hash matches.
* T3 commit the ``action_intent`` (``intended``) and consume the approval in one transaction.
* T4 call the provider with the idempotency key. The fenced transaction factory is built only now.
* T5 commit the ``action_receipt`` and set the intent ``receipted``.
* T6 read the postcondition and set ``confirmed_applied`` or ``confirmed_not_applied``.

A timeout, network error or 5xx at T4 leaves an unknown outcome: the intent becomes ``unresolved``
and no further call is made for that key (R14). Only a ``DefinitiveAdapterError`` raised before the
provider call proves "not applied" (R13.14). A model statement of success never reaches this code
path: the executor sets statuses from provider responses and the postcondition read only (R13.12).

The module holds no SQL. Persistence goes through ``ActionStore``
(``mission_core.repositories.action_store.SqlActionStore``), one fenced transaction per method.
"""

from __future__ import annotations

import asyncio
import hmac
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from agent_runtime.tools.invoker_ports import (
    DefinitiveAdapterError,
    FencedTxProvider,
    ToolContext,
    ToolOutcome,
    ToolResult,
)
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from zogo_observability import Redactor

from mission_core.domain.action_hash import ActionHashInput, action_hash
from mission_core.domain.canonical import canonical_json
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    ApprovalStatus,
    IntentStatus,
    PolicyDecision,
    ToolRegistration,
)
from mission_core.domain.reconcile import retry_key, state_digest
from mission_core.registry.tools import ToolRegistry
from mission_core.services.approval_service import ApprovalRecord, ApprovalRefusedError
from mission_core.services.runner_ports import ActionResult, TaskRow
from mission_core.services.tool_invoker import InvocationScope, ToolCallResult

MEMBER_ROLES = frozenset({"member", "admin", "owner"})
MAX_DESCRIPTION_CHARS = 500
ObservedState = dict[str, object]


class AdapterOutcome(StrEnum):
    COMPLETED = "completed"
    CONFIRMED_NOT_APPLIED = "confirmed_not_applied"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class PreExecutionContext:
    approved: bool
    membership_current: bool
    policy_allowed: bool
    hash_matches: bool


def can_execute(context: PreExecutionContext) -> bool:
    """Pure T2 gate: every condition must hold before an intent is written (R13.2 to R13.4)."""

    return (
        context.approved
        and context.membership_current
        and context.policy_allowed
        and context.hash_matches
    )


def classify_outcome(
    result: ToolResult | None,
    error: Exception | None,
    provider_call_made: bool,
) -> AdapterOutcome:
    """Classify one provider attempt (R13.13 to R13.15).

    ``provider_call_made`` is the adapter's own statement. Not applied is confirmed only when no
    provider call was made. Any error after the call started, and ``unknown``, stay unresolved.
    """

    if isinstance(error, DefinitiveAdapterError):
        return (
            AdapterOutcome.UNRESOLVED
            if provider_call_made
            else AdapterOutcome.CONFIRMED_NOT_APPLIED
        )
    if error is not None or result is None:
        return AdapterOutcome.UNRESOLVED
    if result.outcome is ToolOutcome.COMPLETED:
        return AdapterOutcome.COMPLETED
    if result.outcome is ToolOutcome.DEFINITIVE_NOT_APPLIED and not provider_call_made:
        return AdapterOutcome.CONFIRMED_NOT_APPLIED
    return AdapterOutcome.UNRESOLVED


def idempotency_key(mission_id: UUID, task_id: UUID, operation_index: int = 0) -> str:
    return f"{mission_id}:{task_id}:{operation_index}"


# --------------------------------------------------------------------------- provider port


@dataclass(frozen=True)
class ProviderOperation:
    context: ToolContext
    tool_name: str
    tool_version: str
    target: str
    operation: str
    parameters: dict[str, object]


@dataclass(frozen=True)
class ProviderResponse:
    result: ToolResult
    provider_receipt_id: str | None = None


class ProviderAdapter(Protocol):
    """External system boundary. ``call`` must pass ``idempotency_key`` to the provider (R13.11)."""

    def expected_state(self, op: ProviderOperation) -> ObservedState: ...

    async def call(self, op: ProviderOperation, idempotency_key: str) -> ProviderResponse: ...

    async def read_state(self, target: str) -> ObservedState:
        """Postcondition_Read."""
        ...


class ProviderServerError(Exception):
    """A 5xx from the provider: the outcome is unknown."""


# --------------------------------------------------------------------------- store port


@dataclass(frozen=True)
class IntentRecord:
    intent_id: UUID
    mission_id: UUID
    task_id: UUID | None
    idempotency_key: str
    action_hash: str
    target: str
    operation: str | None
    status: str
    approval_id: UUID | None
    expected_state: ObservedState | None


@dataclass(frozen=True)
class NewIntent:
    intent_id: UUID
    mission_id: UUID
    task_id: UUID
    idempotency_key: str
    action_hash: str
    target: str
    operation: str
    approval_id: UUID | None
    expected_state: ObservedState


@dataclass(frozen=True)
class IntentCommit:
    """``created`` is False when another request holds the key; ``intent`` is the stored row."""

    created: bool
    intent: IntentRecord


class ActionStore(Protocol):
    """Fenced persistence. Each method is one atomic, lease-fenced transaction."""

    def find_intent(self, key: str) -> IntentRecord | None: ...

    def membership_role(self, issuer: str, subject: str) -> str | None:
        """Current role of the Identity_Key in the mission tenant, or None."""
        ...

    def mission_requester(self, mission_id: UUID) -> IdentityKey: ...

    def find_approval(self, task_id: UUID) -> ApprovalRecord | None:
        """Latest approval of the task."""
        ...

    def request_approval(self, record: ApprovalRecord, correlation_id: str) -> None:
        """Insert a pending approval with its event and audit row. No state transition."""
        ...

    def commit_intent(
        self,
        intent: NewIntent,
        consume_hash: str | None,
        now: datetime,
        correlation_id: str,
    ) -> IntentCommit:
        """Insert the intent and, when ``intent.approval_id`` is set, consume the approval in the
        same transaction. Raises ``ApprovalRefusedError`` and writes nothing when refused."""
        ...

    def commit_receipt(
        self,
        intent_id: UUID,
        provider_receipt_id: str | None,
        response_digest: str | None,
        responded_at: datetime,
        correlation_id: str,
    ) -> None: ...

    def finish_intent(
        self,
        intent: IntentRecord,
        status: IntentStatus,
        event_type: str | None,
        payload: dict[str, object],
        correlation_id: str,
    ) -> None: ...

    def record_denial(
        self, mission_id: UUID, tool_name: str, reason_code: str, correlation_id: str
    ) -> None: ...


class PolicyEvaluating(Protocol):
    """``policy.service.PolicyService.evaluate`` (persists a ``policy_decision`` row)."""

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision: ...


# --------------------------------------------------------------------------- executor


def _digest(output: object) -> str:
    return state_digest(output)


def _failed(code: str, *, provider_call_made: bool = False) -> ActionResult:
    return ActionResult("failed", code, provider_call_made=provider_call_made)


class ActionExecutor:
    """Implements ``ActionExecutorPort``."""

    def __init__(
        self,
        registry: ToolRegistry,
        providers: Mapping[tuple[str, str], ProviderAdapter],
        policy: PolicyEvaluating,
        store: ActionStore,
        fenced: FencedTxProvider,
        *,
        redactor: Redactor | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._registry = registry
        self._providers = providers
        self._policy = policy
        self._store = store
        self._fenced = fenced
        self._redactor = redactor or Redactor()
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------ ActionExecutorPort

    async def execute(self, scope: InvocationScope, task: TaskRow) -> ActionResult:
        registration = self._registry.resolve(task.tool_name, task.tool_version)
        if registration is None:
            return _failed("tool_not_permitted")
        return await self.run(scope, registration, dict(task.input), retry=task.retry)

    async def resume(self, scope: InvocationScope, task: TaskRow) -> ActionResult:
        """Continue after a lease loss. Never writes again for a key that has an intent."""

        registration = self._registry.resolve(task.tool_name, task.tool_version)
        if registration is None:
            return _failed("tool_not_permitted")
        key = retry_key(idempotency_key(scope.mission_id, scope.task_id), task.retry)
        existing = self._store.find_intent(key)
        if existing is None:
            return await self.run(scope, registration, dict(task.input), retry=task.retry)
        return await self._from_existing(scope, registration, existing)

    # ------------------------------------------------------------ core sequence

    async def run(
        self,
        scope: InvocationScope,
        registration: ToolRegistration,
        payload: dict[str, object],
        retry: int = 0,
    ) -> ActionResult:
        """``retry`` counts the reconciliations of this task and gives the ``:r{n}`` key suffix."""

        key = retry_key(idempotency_key(scope.mission_id, scope.task_id), retry)

        # T1: stored result, before anything else (R13.7).
        existing = self._store.find_intent(key)
        if existing is not None:
            return await self._from_existing(scope, registration, existing)

        adapter = self._registry.resolve_adapter(registration.name, registration.version)
        provider = self._providers.get((registration.name, registration.version))
        refusal = self._precheck(scope, registration, payload)
        if refusal is not None:
            return refusal
        if adapter is None or provider is None:
            return _failed("tool_not_permitted" if adapter is None else "provider_unavailable")

        try:
            resource, operation = adapter.describe_target(payload)
            ah = ActionHashInput(
                tenant_id=str(scope.tenant_id),
                app_id=scope.app_id,
                mission_id=str(scope.mission_id),
                tool_name=registration.name,
                tool_version=registration.version,
                target_resource=resource,
                operation=operation,
                parameters=payload,
                idempotency_key=key,
            )
            current_hash = action_hash(ah)
        except Exception:  # FloatInParametersError, TypeError from describe_target
            return _failed("tool_input_invalid")

        # T2: policy, membership, approval (R13.2 to R13.4).
        role = self._store.membership_role(scope.actor_issuer, scope.actor_subject)
        membership_current = role in MEMBER_ROLES
        context = ActionContext(
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
            actor_issuer=scope.actor_issuer,
            actor_subject=scope.actor_subject,
            actor_role=role or scope.actor_role,
            mission_id=scope.mission_id,
            tool_name=registration.name,
            tool_version=registration.version,
            resource=resource,
            operation=operation,
        )
        try:
            decision = self._policy.evaluate(
                context,
                registration,
                scope.granted_permissions,
                scope.correlation_id,
                scope.task_id,
            )
        except Exception:
            return _failed("policy_evaluation_failed")

        needs_approval = decision.decision == "require_approval" or registration.approval_mandatory
        policy_allowed = decision.decision in {"allow", "require_approval"}
        approval = self._store.find_approval(scope.task_id) if needs_approval else None
        now = self._clock()
        approved = (not needs_approval) or (
            approval is not None
            and approval.status == ApprovalStatus.APPROVED.value
            and now < approval.expires_at
        )
        hash_matches = (
            not needs_approval
            or approval is None
            or hmac.compare_digest(approval.action_hash, current_hash)
        )
        gate = PreExecutionContext(approved, membership_current, policy_allowed, hash_matches)
        if not can_execute(gate):
            return self._refuse(
                scope,
                registration,
                ah,
                decision,
                approval,
                gate,
                needs_approval,
                resource,
                operation,
                now,
            )

        # T3: intent commit with approval consumption (R13.5, R12.14).
        op = ProviderOperation(
            context=ToolContext(
                tenant_id=str(scope.tenant_id),
                app_id=scope.app_id,
                mission_id=str(scope.mission_id),
                task_id=str(scope.task_id),
                actor_issuer=scope.actor_issuer,
                actor_subject=scope.actor_subject,
                actor_role=scope.actor_role,
                correlation_id=scope.correlation_id,
                tool_invocation_id=str(uuid4()),
                fenced_tx_factory=None,
            ),
            tool_name=registration.name,
            tool_version=registration.version,
            target=resource,
            operation=operation,
            parameters=payload,
        )
        try:
            expected = provider.expected_state(op)
        except Exception:
            return _failed("provider_unavailable")
        approval_id = approval.approval_id if needs_approval and approval is not None else None
        try:
            commit = self._store.commit_intent(
                NewIntent(
                    intent_id=uuid4(),
                    mission_id=scope.mission_id,
                    task_id=scope.task_id,
                    idempotency_key=key,
                    action_hash=current_hash,
                    target=resource,
                    operation=operation,
                    approval_id=approval_id,
                    expected_state=expected,
                ),
                current_hash if approval_id is not None else None,
                now,
                scope.correlation_id,
            )
        except ApprovalRefusedError as exc:
            code = (
                "action_hash_mismatch"
                if exc.code == "action_hash_mismatch"
                else ("approval_not_authorising")
            )
            return _failed(code)
        if not commit.created:
            # Lost the race for this key: the winner owns the call (R13.8).
            return await self._from_existing(scope, registration, commit.intent)

        # T4: provider call with the idempotency key. The fenced factory is built only here (R27.8).
        intent = commit.intent
        db_factory = (
            self._fenced.for_registration(registration) if registration.db_writing else None
        )
        call_op = ProviderOperation(
            context=op.context.model_copy(update={"fenced_tx_factory": db_factory}),
            tool_name=op.tool_name,
            tool_version=op.tool_version,
            target=op.target,
            operation=op.operation,
            parameters=op.parameters,
        )
        error: Exception | None = None
        response: ProviderResponse | None = None
        try:
            call = provider.call(call_op, key)
            if registration.timeout_seconds is not None:
                response = await asyncio.wait_for(call, timeout=registration.timeout_seconds)
            else:
                response = await call
        except Exception as exc:  # timeout, network, 5xx, DefinitiveAdapterError
            error = exc
        call_made = (
            response.result.provider_call_made
            if response is not None
            else not isinstance(error, DefinitiveAdapterError)
        )
        outcome = classify_outcome(response.result if response else None, error, call_made)

        if outcome is AdapterOutcome.CONFIRMED_NOT_APPLIED:
            self._store.finish_intent(
                intent,
                IntentStatus.CONFIRMED_NOT_APPLIED,
                "action_not_applied",
                {"intent_id": str(intent.intent_id), "provider_call_made": False},
                scope.correlation_id,
            )
            return _failed("action_not_applied")
        if outcome is AdapterOutcome.UNRESOLVED or response is None:
            self._store.finish_intent(
                intent,
                IntentStatus.UNRESOLVED,
                "action_unresolved",
                {
                    "intent_id": str(intent.intent_id),
                    "reason": type(error).__name__ if error else "outcome_unknown",
                },
                scope.correlation_id,
            )
            return ActionResult("unresolved", "action_unresolved", provider_call_made=True)

        # T5: receipt commit before anything else happens (R13.6).
        digest = _digest(response.result.output) if response.provider_receipt_id is None else None
        self._store.commit_receipt(
            intent.intent_id,
            response.provider_receipt_id,
            digest,
            self._clock(),
            scope.correlation_id,
        )
        return await self._postcondition(
            scope, provider, intent, response.result.output, expected=expected
        )

    # ------------------------------------------------------------ helpers

    def _precheck(
        self, scope: InvocationScope, registration: ToolRegistration, payload: dict[str, object]
    ) -> ActionResult | None:
        """Allowlist, permissions and input schema. No tool code and no store write on failure."""

        if (registration.name, registration.version) not in scope.allowlist:
            return _failed("tool_not_permitted")
        if not registration.permissions <= scope.granted_permissions:
            return _failed("tool_not_permitted")
        try:
            canonical_json(payload)  # rejects floats inside parameters (R12.17)
            Draft202012Validator(registration.input_schema).validate(payload)
        except Exception:
            return _failed("tool_input_invalid")
        return None

    async def _from_existing(
        self, scope: InvocationScope, registration: ToolRegistration, intent: IntentRecord
    ) -> ActionResult:
        ref = f"action_intent:{intent.intent_id}"
        if intent.status == IntentStatus.CONFIRMED_APPLIED.value:
            return ActionResult("completed", output_ref=ref)
        if intent.status == IntentStatus.CONFIRMED_NOT_APPLIED.value:
            return _failed("action_not_applied")
        if intent.status == IntentStatus.RECEIPTED.value:
            provider = self._providers.get((registration.name, registration.version))
            if provider is None:
                return _failed("provider_unavailable", provider_call_made=True)
            return await self._postcondition(
                scope, provider, intent, None, expected=intent.expected_state or {}
            )
        # intended (in flight or crashed before a receipt) or unresolved: never call again (R14).
        return ActionResult("unresolved", "action_unresolved", provider_call_made=True)

    async def _postcondition(
        self,
        scope: InvocationScope,
        provider: ProviderAdapter,
        intent: IntentRecord,
        output: dict[str, Any] | None,
        *,
        expected: ObservedState,
    ) -> ActionResult:
        """T6 (R13.9, R13.10). A read failure leaves the intent ``receipted`` (resume rule)."""

        try:
            observed = await provider.read_state(intent.target)
        except Exception:
            return _failed("postcondition_read_failed", provider_call_made=True)
        applied = observed == expected
        payload: dict[str, object] = {
            "intent_id": str(intent.intent_id),
            "observed_sha256": _digest(observed),
            "expected_sha256": _digest(expected),
        }
        if applied:
            self._store.finish_intent(
                intent,
                IntentStatus.CONFIRMED_APPLIED,
                "action_postcondition_confirmed",
                payload,
                scope.correlation_id,
            )
            return ActionResult(
                "completed",
                output_ref=f"action_intent:{intent.intent_id}",
                provider_call_made=True,
                output=output,
            )
        self._store.finish_intent(
            intent,
            IntentStatus.CONFIRMED_NOT_APPLIED,
            "action_postcondition_failed",
            payload,
            scope.correlation_id,
        )
        return _failed("action_postcondition_failed", provider_call_made=True)

    def _refuse(
        self,
        scope: InvocationScope,
        registration: ToolRegistration,
        ah: ActionHashInput,
        decision: PolicyDecision,
        approval: ApprovalRecord | None,
        gate: PreExecutionContext,
        needs_approval: bool,
        resource: str,
        operation: str,
        now: datetime,
    ) -> ActionResult:
        """Map a failed gate to a result. Makes no provider call and writes no intent."""

        if not gate.membership_current:
            self._store.record_denial(
                scope.mission_id, registration.name, "actor_not_authorised", scope.correlation_id
            )
            return ActionResult("policy_denied", "actor_not_authorised")
        if not gate.policy_allowed:
            self._store.record_denial(
                scope.mission_id, registration.name, decision.reason_code, scope.correlation_id
            )
            return ActionResult("policy_denied", "policy_denied_at_execution")
        if not gate.hash_matches:
            return _failed("action_hash_mismatch")
        if needs_approval and not gate.approved:
            if approval is None:
                if decision.approval_ttl_seconds is None:
                    # Mandatory approval but the policy gave no TTL: fail closed, no request.
                    self._store.record_denial(
                        scope.mission_id,
                        registration.name,
                        "approval_required_without_ttl",
                        scope.correlation_id,
                    )
                    return ActionResult("policy_denied", "approval_required_without_ttl")
                self._request_approval(scope, ah, decision, resource, operation, now)
                return ActionResult("awaiting_approval")
            if approval.status == ApprovalStatus.PENDING.value and now < approval.expires_at:
                return ActionResult("awaiting_approval")
            return _failed("approval_not_authorising")
        return _failed("action_gate_failed")

    def _request_approval(
        self,
        scope: InvocationScope,
        ah: ActionHashInput,
        decision: PolicyDecision,
        resource: str,
        operation: str,
        now: datetime,
    ) -> None:
        ttl = decision.approval_ttl_seconds
        if ttl is None:
            raise ValueError("an approval requires a TTL from the policy decision")
        description = self._redactor.redact_text(f"{ah.tool_name}: {operation} on {resource}")
        requester = self._store.mission_requester(scope.mission_id)
        record = ApprovalRecord(
            approval_id=uuid4(),
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
            mission_id=scope.mission_id,
            task_id=scope.task_id,
            action_hash=action_hash(ah),
            action_summary={
                "description": description[:MAX_DESCRIPTION_CHARS],
                "tool_name": ah.tool_name,
                "tool_version": ah.tool_version,
                "target_resource": ah.target_resource,
                "operation": ah.operation,
                "allow_self_approval": decision.allow_self_approval is True,
            },
            requester=requester,
            approver=None,
            status=ApprovalStatus.PENDING.value,
            rationale=None,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )
        self._store.request_approval(record, scope.correlation_id)


# --------------------------------------------------------------------------- invoker wiring


class InvokerActionDelegate:
    """Adapts ``ActionExecutor`` to the ``ToolInvoker`` ``ActionDelegate`` Protocol."""

    def __init__(self, executor: ActionExecutor) -> None:
        self._executor = executor

    async def execute(
        self,
        scope: InvocationScope,
        registration: ToolRegistration,
        payload: dict[str, object],
        invocation_id: UUID,
    ) -> ToolCallResult:
        result = await self._executor.run(scope, registration, payload)
        status: Literal["completed", "denied", "failed"]
        if result.status == "completed":
            return ToolCallResult("completed", invocation_id, None, result.output)
        if result.status == "policy_denied":
            return ToolCallResult("denied", invocation_id, "tool_policy_denied")
        if result.status == "awaiting_approval":
            return ToolCallResult("denied", invocation_id, "awaiting_approval")
        status = "failed"
        return ToolCallResult(status, invocation_id, result.error_code or "tool_execution_failed")


# --------------------------------------------------------------------------- test provider


class FakeProvider:
    """Counting provider fake. ``calls`` counts writes, ``reads`` counts postcondition reads.

    ``fail_with`` makes the next calls raise: ``"timeout"`` (``TimeoutError``), ``"5xx"``
    (``ProviderServerError``) or ``"definitive"`` (``DefinitiveAdapterError``, no call made).
    The simulated external state changes only on a call that reaches the provider.
    """

    def __init__(self, fail_with: Literal["timeout", "5xx", "definitive"] | None = None) -> None:
        self.calls: list[tuple[ProviderOperation, str]] = []
        self.reads = 0
        self.fail_with = fail_with
        self.state: dict[str, ObservedState] = {}
        self.apply_on_failure = False
        self.skip_apply = False

    @property
    def keys(self) -> list[str]:
        return [key for _, key in self.calls]

    def expected_state(self, op: ProviderOperation) -> ObservedState:
        return {"applied": True, "operation": op.operation}

    async def call(self, op: ProviderOperation, idempotency_key: str) -> ProviderResponse:
        if self.fail_with == "definitive":
            raise DefinitiveAdapterError("rejected before any provider call")
        self.calls.append((op, idempotency_key))
        if self.fail_with == "timeout":
            if self.apply_on_failure:
                self.state[op.target] = self.expected_state(op)
            raise TimeoutError("provider timed out")
        if self.fail_with == "5xx":
            raise ProviderServerError("provider returned 503")
        if not self.skip_apply:
            self.state[op.target] = self.expected_state(op)
        return ProviderResponse(
            ToolResult(outcome=ToolOutcome.COMPLETED, provider_call_made=True, output={"ok": True}),
            provider_receipt_id=f"receipt-{idempotency_key}",
        )

    async def read_state(self, target: str) -> ObservedState:
        self.reads += 1
        return dict(self.state.get(target, {}))
