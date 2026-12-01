"""Mission audit and observability acceptance helpers."""

from __future__ import annotations

import asyncio
import logging
from uuid import uuid4

import pytest
from agent_runtime.runtime import AgentResult, FakeRuntime
from mission_core.repositories.mission_entities import (
    AuditAction,
    prepare_audit_payload,
)
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner
from model_gateway.interfaces import Usage
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from zogo_observability import (
    Redactor,
    configure_tracing,
    log_mission_terminal,
    reset_tracing,
)


def test_all_audit_actions_are_present() -> None:
    required = {
        "mission_created",
        "state_transition",
        "cancel_requested",
        "approval_requested",
        "approval_decided",
        "approval_expired",
        "approval_consumed",
        "policy_denied",
        "tool_denied",
        "action_intent_recorded",
        "action_unresolved",
        "reconciled",
        "terminal_hook_failed",
        "verification_completed",
    }
    assert {action.value for action in AuditAction} == required


def test_payload_is_redacted_and_overflow_moves_to_evidence_ref() -> None:
    redactor = Redactor({"ZOGO_TEST_TOKEN": "canary-value"})
    safe, evidence_id = prepare_audit_payload(
        {"credential": "canary-value", "safe": "kept"},
        redactor,
    )
    assert evidence_id is None
    assert safe["credential"] == "[REDACTED]"

    safe, evidence_id = prepare_audit_payload(
        {"content": "x" * 17000},
        Redactor({}),
    )
    assert evidence_id is not None
    assert "content_ref" in safe


def test_terminal_state_log_contains_only_structured_identity_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = logging.getLogger("mission-terminal-test")
    with caplog.at_level(logging.ERROR, logger=logger.name):
        log_mission_terminal(
            logger,
            mission_id="mission-1",
            state="failed",
            state_reason="verification_failed",
            correlation_id="corr-12345",
        )
    record = caplog.records[-1]
    message = record.getMessage()
    assert "mission-1" in message
    assert "verification_failed" in message
    assert "corr-12345" in message


def test_worker_plan_has_mission_and_agent_run_spans() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing(span_exporter=exporter)
    try:
        assert provider is not None
        runtime = FakeRuntime(
            [
                AgentResult(
                    run_id=uuid4(),
                    outcome="completed",
                    output={"tasks": []},
                    usage=Usage(
                        tokens_in=0, tokens_out=0, cost_micro_usd=0, usage_source="estimated"
                    ),
                    steps=0,
                    tool_calls=0,
                    repair_attempts=0,
                    model_profile_used="fake",
                )
            ]
        )
        runner = WorkerRunner(runtime, object())
        claim = WorkerClaim(
            tenant_id=str(uuid4()),
            app_id="cloud",
            mission_id=str(uuid4()),
            dispatch_id=str(uuid4()),
            correlation_id="mission-cor-123",
        )
        tasks = asyncio.run(runner.plan(claim, "inspect"))
        assert tasks == []
        provider.force_flush()
        spans = exporter.get_finished_spans()
        names = {span.name for span in spans}
        assert {"mission", "agent_run"} <= names
        for span in spans:
            attributes = dict(span.attributes or {})
            assert attributes["zogo.correlation_id"] == "mission-cor-123"
            assert attributes["zogo.tenant_id"] == claim.tenant_id
            assert attributes["zogo.app_id"] == "cloud"
            assert attributes["zogo.mission_id"] == claim.mission_id
    finally:
        reset_tracing()
