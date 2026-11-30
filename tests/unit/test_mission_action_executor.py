"""ActionExecutor T1 to T6 with a counting FakeProvider (R13, R12.13/14, R27.8)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.tools.invoker_ports import ToolContext, ToolOutcome, ToolResult
from mission_core.domain.action_hash import ActionHashInput, action_hash
from mission_core.domain.identity import IdentityKey
from mission_core.domain.models import (
    ActionContext,
    IntentStatus,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry
from mission_core.services.action_executor import (
    ActionExecutor,
    FakeProvider,
    IntentCommit,
    IntentRecord,
    InvokerActionDelegate,
    NewIntent,
    ProviderOperation,
    ProviderResponse,
    idempotency_key,
)
from mission_core.services.approval_service import ApprovalRecord, ApprovalRefusedError
from mission_core.services.runner_ports import TaskRow
from mission_core.services.tool_invoker import InvocationScope

NOW = datetime(2025, 1, 1, tzinfo=UTC)
TENANT = uuid4()
OUT: dict[str, object] = {"type": "object"}
IN: dict[str, object] = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
    "additionalProperties": False,
}


class WriteAdapter:
    name = "cloud_restart"
    version = "1"
    permissions = frozenset({"cloud.write"})

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return f"service/{arguments['name']}", "restart"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        raise AssertionError("the executor must not call the tool adapter directly")


class FakePolicy:
    def __init__(self, decision: str = "allow") -> None:
        self.decision = decision
        self.calls: list[ActionContext] = []

    def evaluate(
        self,
        context: ActionContext,
        tool: ToolRegistration,
        granted_permissions: frozenset[str],
        correlation_id: str,
        task_id: UUID | None = None,
    ) -> PolicyDecision:
        self.calls.append(context)
        return PolicyDecision(
            decision=self.decision,  # type: ignore[arg-type]
            reason_code="test",
            policy_version=1,
            approval_ttl_seconds=900 if self.decision == "require_approval" else None,
        )


class MemStore:
    def __init__(self) -> None:
        self.intents: dict[str, IntentRecord] = {}
        self.receipts: list[UUID] = []
        self.events: list[str] = []
        self.role: str | None = "member"
        self.approval: ApprovalRecord | None = None
        self.requested: list[ApprovalRecord] = []
        self.denials: list[str] = []
        self.consumed = False
        self.identities: list[tuple[str, str]] = []

    def find_intent(self, key: str) -> IntentRecord | None:
        return self.intents.get(key)

    def membership_role(self, issuer: str, subject: str) -> str | None:
        self.identities.append((issuer, subject))
        return self.role

    def mission_requester(self, mission_id: UUID) -> IdentityKey:
        return IdentityKey("iss", "alice")

    def find_approval(self, task_id: UUID) -> ApprovalRecord | None:
        return self.approval

    def request_approval(self, record: ApprovalRecord, correlation_id: str) -> None:
        self.requested.append(record)
        self.approval = record

    def commit_intent(
        self, intent: NewIntent, consume_hash: str | None, now: datetime, correlation_id: str
    ) -> IntentCommit:
        if intent.idempotency_key in self.intents:
            return IntentCommit(False, self.intents[intent.idempotency_key])
        if intent.approval_id is not None:
            assert self.approval is not None
            if consume_hash != self.approval.action_hash:
                raise ApprovalRefusedError("action_hash_mismatch")
            self.consumed = True
            self.approval = replace(self.approval, status="consumed")
        record = IntentRecord(
            intent.intent_id,
            intent.mission_id,
            intent.task_id,
            intent.idempotency_key,
            intent.action_hash,
            intent.target,
            intent.operation,
            "intended",
            intent.approval_id,
            intent.expected_state,
        )
        self.intents[intent.idempotency_key] = record
        return IntentCommit(True, record)

    def commit_receipt(
        self,
        intent_id: UUID,
        provider_receipt_id: str | None,
        response_digest: str | None,
        responded_at: datetime,
        correlation_id: str,
    ) -> None:
        assert provider_receipt_id or response_digest
        self.receipts.append(intent_id)
        self._set(intent_id, "receipted")

    def finish_intent(
        self,
        intent: IntentRecord,
        status: IntentStatus,
        event_type: str | None,
        payload: dict[str, object],
        correlation_id: str,
    ) -> None:
        self._set(intent.intent_id, status.value)
        if event_type:
            self.events.append(event_type)

    def record_denial(
        self, mission_id: UUID, tool_name: str, reason_code: str, correlation_id: str
    ) -> None:
        self.denials.append(reason_code)

    def _set(self, intent_id: UUID, status: str) -> None:
        for key, rec in self.intents.items():
            if rec.intent_id == intent_id:
                self.intents[key] = replace(rec, status=status)

    def status(self) -> str | None:
        return next(iter(self.intents.values())).status if self.intents else None


class Fenced:
    def __init__(self) -> None:
        self.built = 0

    def for_registration(self, registration: object) -> Any:
        self.built += 1
        return None


class Rig:
    def __init__(
        self,
        decision: str = "allow",
        provider: FakeProvider | None = None,
        approval_mandatory: bool = False,
    ) -> None:
        self.registration = ToolRegistration(
            name="cloud_restart",
            version="1",
            input_schema=IN,
            output_schema=OUT,
            permissions=frozenset({"cloud.write"}),
            sensitivity=Sensitivity.PRODUCTION_CHANGE,
            idempotent_safe=False,
            description="Restart a service",
            approval_mandatory=approval_mandatory,
        )
        registry = ToolRegistry()
        registry.register(self.registration, WriteAdapter())
        self.provider = provider or FakeProvider()
        self.store = MemStore()
        self.policy = FakePolicy(decision)
        self.fenced = Fenced()
        self.now = NOW
        self.executor = ActionExecutor(
            registry,
            {("cloud_restart", "1"): self.provider},
            self.policy,
            self.store,
            self.fenced,
            clock=lambda: self.now,
        )
        self.mission_id = uuid4()
        self.task_id = uuid4()
        self.scope = InvocationScope(
            tenant_id=TENANT,
            app_id="cloud",
            mission_id=self.mission_id,
            task_id=self.task_id,
            agent_run_id=None,
            actor_issuer="zogo-system",
            actor_subject="worker-1",
            actor_role="system",
            correlation_id="corr-1",
            allowlist=frozenset({("cloud_restart", "1")}),
            granted_permissions=frozenset({"cloud.write"}),
        )
        self.task = TaskRow(
            self.task_id, "restart", "running", "cloud_restart", "1", {"name": "api"}
        )

    @property
    def key(self) -> str:
        return idempotency_key(self.mission_id, self.task_id)

    def hash(self, payload: dict[str, object] | None = None) -> str:
        return action_hash(
            ActionHashInput(
                str(TENANT),
                "cloud",
                str(self.mission_id),
                "cloud_restart",
                "1",
                "service/api",
                "restart",
                payload or {"name": "api"},
                self.key,
            )
        )

    def approval(self, status: str = "approved", **over: Any) -> ApprovalRecord:
        base = ApprovalRecord(
            approval_id=uuid4(),
            tenant_id=TENANT,
            app_id="cloud",
            mission_id=self.mission_id,
            task_id=self.task_id,
            action_hash=self.hash(),
            action_summary={"tool_name": "cloud_restart"},
            requester=IdentityKey("iss", "alice"),
            approver=IdentityKey("iss", "bob"),
            status=status,
            rationale=None,
            created_at=NOW,
            expires_at=NOW + timedelta(minutes=10),
        )
        return replace(base, **over)

    def run(self) -> Any:
        return asyncio.run(self.executor.execute(self.scope, self.task))


def test_happy_path_t1_to_t6_one_call_with_idempotency_key() -> None:
    rig = Rig()
    result = rig.run()
    assert result.status == "completed"
    assert result.provider_call_made is True
    assert rig.provider.keys == [rig.key]
    assert rig.store.status() == "confirmed_applied"
    assert len(rig.store.receipts) == 1
    assert rig.fenced.built == 0  # not db_writing
    assert rig.store.identities == [("zogo-system", "worker-1")]


def test_duplicate_request_returns_stored_result_without_second_call() -> None:
    rig = Rig()
    first = rig.run()
    second = rig.run()
    assert first.status == second.status == "completed"
    assert len(rig.provider.calls) == 1
    assert second.output_ref == first.output_ref


def test_five_concurrent_duplicates_make_one_provider_call() -> None:
    rig = Rig()

    async def go() -> list[Any]:
        return list(
            await asyncio.gather(*(rig.executor.execute(rig.scope, rig.task) for _ in range(5)))
        )

    results = asyncio.run(go())
    assert len(rig.provider.calls) == 1
    assert sum(r.status == "completed" for r in results) >= 1
    assert all(r.status in {"completed", "unresolved"} for r in results)


@pytest.mark.parametrize(
    ("role", "decision", "code"),
    [
        (None, "allow", "actor_not_authorised"),
        ("viewer", "allow", "actor_not_authorised"),
        ("member", "deny", "policy_denied_at_execution"),
    ],
)
def test_gate_failures_make_zero_provider_calls(role: str | None, decision: str, code: str) -> None:
    rig = Rig(decision)
    rig.store.role = role
    result = rig.run()
    assert result.status == "policy_denied"
    assert result.error_code == code
    assert rig.provider.calls == []
    assert rig.store.intents == {}
    assert len(rig.policy.calls) == 1  # re-evaluated at execution (R13.2)


def test_allowlist_permission_and_schema_failures_make_zero_calls() -> None:
    rig = Rig()
    bad_scope = replace(rig.scope, allowlist=frozenset())
    assert asyncio.run(rig.executor.execute(bad_scope, rig.task)).error_code == "tool_not_permitted"
    no_perm = replace(rig.scope, granted_permissions=frozenset())
    assert asyncio.run(rig.executor.execute(no_perm, rig.task)).error_code == "tool_not_permitted"
    bad_task = replace(rig.task, input={"name": 5})
    assert asyncio.run(rig.executor.execute(rig.scope, bad_task)).error_code == "tool_input_invalid"
    float_task = replace(rig.task, input={"name": "x", "extra": 1.5})
    assert asyncio.run(rig.executor.execute(rig.scope, float_task)).error_code == (
        "tool_input_invalid"
    )
    assert rig.provider.calls == [] and rig.store.intents == {}


def test_require_approval_without_approval_requests_one_and_stops() -> None:
    rig = Rig("require_approval")
    result = rig.run()
    assert result.status == "awaiting_approval"
    assert len(rig.store.requested) == 1
    assert rig.store.requested[0].action_hash == rig.hash()
    assert rig.provider.calls == []
    again = rig.run()  # pending approval: no second request
    assert again.status == "awaiting_approval"
    assert len(rig.store.requested) == 1


def test_approval_mandatory_tool_needs_approval_even_when_policy_allows() -> None:
    rig = Rig("allow", approval_mandatory=True)
    assert rig.run().status == "policy_denied"  # fails closed: no TTL to build an approval
    assert rig.provider.calls == [] and rig.store.intents == {}
    approved = Rig("allow", approval_mandatory=True)
    approved.store.approval = approved.approval()
    assert approved.run().status == "completed"
    assert approved.store.consumed is True


@pytest.mark.parametrize(
    ("status", "over", "code"),
    [
        ("denied", {}, "approval_not_authorising"),
        ("expired", {}, "approval_not_authorising"),
        ("consumed", {}, "approval_not_authorising"),
        ("approved", {"expires_at": NOW - timedelta(seconds=1)}, "approval_not_authorising"),
        ("approved", {"action_hash": "0" * 64}, "action_hash_mismatch"),
    ],
)
def test_unusable_approval_makes_zero_calls(status: str, over: dict[str, Any], code: str) -> None:
    rig = Rig("require_approval")
    rig.store.approval = rig.approval(status, **over)
    result = rig.run()
    assert result.status == "failed"
    assert result.error_code == code
    assert rig.provider.calls == [] and rig.store.intents == {}


def test_approved_matching_approval_is_consumed_with_the_intent() -> None:
    rig = Rig("require_approval")
    rig.store.approval = rig.approval()
    result = rig.run()
    assert result.status == "completed"
    assert rig.store.consumed is True
    assert len(rig.provider.calls) == 1
    # the approval cannot authorise a second action
    rig.store.intents.clear()
    assert rig.run().status == "failed"
    assert len(rig.provider.calls) == 1


@pytest.mark.parametrize("failure", ["timeout", "5xx"])
def test_timeout_or_5xx_is_unresolved_and_never_retried(failure: str) -> None:
    rig = Rig(provider=FakeProvider(fail_with=failure))  # type: ignore[arg-type]
    result = rig.run()
    assert result.status == "unresolved"
    assert result.provider_call_made is True
    assert rig.store.status() == "unresolved"
    assert "action_unresolved" in rig.store.events
    assert len(rig.provider.calls) == 1
    again = rig.run()
    assert again.status == "unresolved"
    assert len(rig.provider.calls) == 1  # no further call for the key
    assert rig.provider.reads == 0


def test_definitive_adapter_error_is_confirmed_not_applied_and_fails_the_task() -> None:
    rig = Rig(provider=FakeProvider(fail_with="definitive"))
    result = rig.run()
    assert result.status == "failed"
    assert result.error_code == "action_not_applied"
    assert result.provider_call_made is False
    assert rig.store.status() == "confirmed_not_applied"
    assert rig.store.events == ["action_not_applied"]
    assert "action_unresolved" not in rig.store.events
    assert rig.provider.calls == []
    # a repeat returns the stored result, still no call
    assert rig.run().error_code == "action_not_applied"


def test_definitive_result_with_provider_call_made_stays_unresolved() -> None:
    class Odd(FakeProvider):
        async def call(self, op: ProviderOperation, idempotency_key: str) -> ProviderResponse:
            self.calls.append((op, idempotency_key))
            return ProviderResponse(
                ToolResult(
                    outcome=ToolOutcome.DEFINITIVE_NOT_APPLIED,
                    provider_call_made=True,
                    error_code="x",
                ),
                provider_receipt_id="r",
            )

    rig = Rig(provider=Odd())
    assert rig.run().status == "unresolved"
    assert rig.store.status() == "unresolved"


def test_postcondition_mismatch_fails_the_task() -> None:
    provider = FakeProvider()
    provider.skip_apply = True
    rig = Rig(provider=provider)
    result = rig.run()
    assert result.status == "failed"
    assert result.error_code == "action_postcondition_failed"
    assert rig.store.status() == "confirmed_not_applied"
    assert rig.store.events == ["action_postcondition_failed"]
    assert len(rig.store.receipts) == 1


def test_resume_of_receipted_intent_reads_state_and_never_writes() -> None:
    rig = Rig()
    rig.run()
    key = rig.key
    rig.store.intents[key] = replace(rig.store.intents[key], status="receipted")
    calls_before = len(rig.provider.calls)
    result = asyncio.run(rig.executor.resume(rig.scope, rig.task))
    assert result.status == "completed"
    assert len(rig.provider.calls) == calls_before
    assert rig.store.status() == "confirmed_applied"


def test_model_claim_of_success_cannot_set_status() -> None:
    # The only input that reaches the executor is the validated task input. A "status" field is
    # rejected by the schema, so no model text can mark an intent applied.
    rig = Rig()
    forged = replace(rig.task, input={"name": "api", "status": "confirmed_applied"})
    assert asyncio.run(rig.executor.execute(rig.scope, forged)).error_code == "tool_input_invalid"
    assert rig.store.intents == {}


def test_invoker_delegate_maps_results() -> None:
    rig = Rig()
    delegate = InvokerActionDelegate(rig.executor)
    done = asyncio.run(delegate.execute(rig.scope, rig.registration, {"name": "api"}, uuid4()))
    assert done.status == "completed"
    rig.store.role = None
    rig2 = Rig()
    rig2.store.role = None
    denied = asyncio.run(
        InvokerActionDelegate(rig2.executor).execute(
            rig2.scope, rig2.registration, {"name": "api"}, uuid4()
        )
    )
    assert denied.status == "denied"
    assert rig2.provider.calls == []
