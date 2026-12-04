"""ToolInvoker: gated, schema-validated, recorded tool calls (R10, R25, R27).

The invoker never executes a write-capable tool itself. It hands the call to an
``ActionDelegate`` (the ActionExecutor), which owns intent, approval and receipt rules.
Policy decisions come from a ``PolicyDecider`` Protocol, so this module does not import
the policy package.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from agent_runtime.tools.invoker_ports import (
    FencedTxProvider,
    ToolContext,
    ToolOutcome,
    ToolResult,
)
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from jsonschema.exceptions import SchemaError  # type: ignore[import-untyped]
from zogo_observability import Redactor

from mission_core.domain.canonical import canonical_json
from mission_core.domain.models import (
    ActionContext,
    FloatInParametersError,
    PolicyDecision,
    Sensitivity,
    ToolRegistration,
)
from mission_core.registry.tools import ToolRegistry

SUMMARY_LIMIT = 1024

InvocationStatus = Literal["completed", "denied", "failed"]


@dataclass(frozen=True)
class InvocationScope:
    """Server-derived scope of one call. No field comes from the model or the client."""

    tenant_id: UUID
    app_id: str
    mission_id: UUID
    task_id: UUID
    agent_run_id: UUID | None
    actor_issuer: str
    actor_subject: str
    actor_role: str
    correlation_id: str
    allowlist: frozenset[tuple[str, str]]
    granted_permissions: frozenset[str]


@dataclass(frozen=True)
class ToolCallResult:
    status: InvocationStatus
    invocation_id: UUID
    error_code: str | None = None
    output: dict[str, Any] | None = None


class InvocationSink(Protocol):
    def insert(
        self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]
    ) -> None: ...


class ToolEventSink(Protocol):
    def append(
        self,
        mission_id: UUID,
        event_type: str,
        correlation_id: str,
        payload: dict[str, object],
    ) -> None: ...


class PolicyDecider(Protocol):
    def decide(
        self,
        context: ActionContext,
        sensitivity: Sensitivity,
        approval_mandatory: bool,
    ) -> PolicyDecision: ...


class DisabledTools(Protocol):
    def is_disabled(self, name: str, version: str) -> bool: ...


class ActionDelegate(Protocol):
    async def execute(
        self,
        scope: InvocationScope,
        registration: ToolRegistration,
        payload: dict[str, object],
        invocation_id: UUID,
    ) -> ToolCallResult: ...


class ToolInvoker:
    def __init__(
        self,
        registry: ToolRegistry,
        invocations: InvocationSink,
        events: ToolEventSink,
        policy: PolicyDecider,
        fenced: FencedTxProvider,
        *,
        redactor: Redactor | None = None,
        disabled: DisabledTools | None = None,
        write_delegate: ActionDelegate | None = None,
    ) -> None:
        self._registry = registry
        self._invocations = invocations
        self._events = events
        self._policy = policy
        self.fenced = fenced
        self._redactor = redactor or Redactor()
        self._disabled = disabled
        self._write_delegate = write_delegate

    async def call(
        self,
        scope: InvocationScope,
        name: str,
        version: str,
        payload: dict[str, object],
    ) -> ToolCallResult:
        invocation_id = uuid4()
        started = time.monotonic()
        input_hash = self._input_hash(payload)
        summary = self._summary(payload)

        def record(
            status: InvocationStatus,
            error_code: str | None,
            output: dict[str, Any] | None = None,
        ) -> ToolCallResult:
            result_ref: dict[str, object] | None = None
            if status == "completed" and output is not None:
                result_ref = {"output_sha256": self._input_hash(output)}
            self._invocations.insert(
                scope.mission_id,
                scope.agent_run_id,
                {
                    "invocation_id": invocation_id,
                    "tool_name": name,
                    "tool_version": version,
                    "input_hash": input_hash,
                    "redacted_input_summary": summary,
                    "result_ref": result_ref,
                    "status": status,
                    "error_code": error_code,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "correlation_id": scope.correlation_id,
                },
            )
            if status == "denied":
                self._events.append(
                    scope.mission_id,
                    "tool_denied",
                    scope.correlation_id,
                    {"tool_name": name, "tool_version": version, "error_code": error_code},
                )
            return ToolCallResult(status, invocation_id, error_code, output)

        registration = self._registry.resolve(name, version)
        adapter = self._registry.resolve_adapter(name, version)
        if registration is None or adapter is None or (name, version) not in scope.allowlist:
            return record("denied", "tool_not_permitted")
        if not registration.permissions <= scope.granted_permissions:
            return record("denied", "tool_not_permitted")
        if self._disabled is not None and self._disabled.is_disabled(name, version):
            return record("denied", "tool_disabled_selfcheck")

        try:
            canonical_json(payload)
            Draft202012Validator(registration.input_schema).validate(payload)
        except SchemaError:
            return record("failed", "tool_schema_invalid")
        except Exception:  # jsonschema.ValidationError, FloatInParametersError, TypeError
            return record("failed", "tool_input_invalid")

        if ToolRegistry.is_write_capable(registration):
            if self._write_delegate is None:
                return record("denied", "tool_write_requires_executor")
            delegated = await self._write_delegate.execute(
                scope, registration, payload, invocation_id
            )
            return record(delegated.status, delegated.error_code, delegated.output)

        resource, operation = adapter.describe_target(payload)
        decision = self._policy.decide(
            ActionContext(
                tenant_id=scope.tenant_id,
                app_id=scope.app_id,
                actor_issuer=scope.actor_issuer,
                actor_subject=scope.actor_subject,
                actor_role=scope.actor_role,
                mission_id=scope.mission_id,
                tool_name=name,
                tool_version=version,
                resource=resource,
                operation=operation,
            ),
            registration.sensitivity,
            registration.approval_mandatory,
        )
        if decision.decision != "allow":
            return record("denied", "tool_policy_denied")

        context = ToolContext(
            tenant_id=str(scope.tenant_id),
            app_id=scope.app_id,
            mission_id=str(scope.mission_id),
            task_id=str(scope.task_id),
            actor_issuer=scope.actor_issuer,
            actor_subject=scope.actor_subject,
            actor_role=scope.actor_role,
            correlation_id=scope.correlation_id,
            tool_invocation_id=str(invocation_id),
            fenced_tx_factory=(
                self.fenced.for_registration(registration) if registration.db_writing else None
            ),
        )
        try:
            result = await self._run(adapter.execute(context, payload), registration)
        except TimeoutError:
            return record("failed", "tool_timeout")
        except Exception:
            return record("failed", "tool_execution_failed")
        if not isinstance(result, ToolResult) or result.outcome is not ToolOutcome.COMPLETED:
            return record("failed", "tool_execution_failed")

        try:
            Draft202012Validator(registration.output_schema).validate(result.output)
        except Exception:
            return record("failed", "tool_output_invalid")
        return record("completed", None, result.output)

    @staticmethod
    async def _run(awaitable: Any, registration: ToolRegistration) -> ToolResult:
        if registration.timeout_seconds is None:
            result: ToolResult = await awaitable
            return result
        result = await asyncio.wait_for(awaitable, timeout=registration.timeout_seconds)
        return result

    @staticmethod
    def _input_hash(value: object) -> str:
        try:
            data = canonical_json(value)
        except (FloatInParametersError, TypeError, ValueError):
            data = json.dumps(value, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(data).hexdigest()

    def _summary(self, payload: dict[str, object]) -> str:
        redacted = self._redactor.redact(payload)
        text = json.dumps(redacted, sort_keys=True, separators=(",", ":"), default=str)
        return self._redactor.redact_text(text)[:SUMMARY_LIMIT]
