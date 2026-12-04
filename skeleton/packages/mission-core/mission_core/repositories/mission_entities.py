"""Repositories for mission entities beyond the core mission/task tables."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session
from zogo_observability import Redactor

from mission_core.services.verification_engine import RuleSpec


@dataclass(frozen=True)
class ActorIdentity:
    issuer: str
    subject: str


class AuditAction(StrEnum):
    MISSION_CREATED = "mission_created"
    STATE_TRANSITION = "state_transition"
    CANCEL_REQUESTED = "cancel_requested"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_DECIDED = "approval_decided"
    APPROVAL_EXPIRED = "approval_expired"
    APPROVAL_CONSUMED = "approval_consumed"
    POLICY_DENIED = "policy_denied"
    TOOL_DENIED = "tool_denied"
    ACTION_INTENT_RECORDED = "action_intent_recorded"
    ACTION_UNRESOLVED = "action_unresolved"
    RECONCILED = "reconciled"
    TERMINAL_HOOK_FAILED = "terminal_hook_failed"
    VERIFICATION_COMPLETED = "verification_completed"


MAX_AUDIT_PAYLOAD_BYTES = 16384


def prepare_audit_payload(
    payload: dict[str, object],
    redactor: Redactor,
) -> tuple[dict[str, object], str | None]:
    safe_payload = redactor.redact(payload)
    if not isinstance(safe_payload, dict):
        safe_payload = {"value": safe_payload}
    payload_bytes = json.dumps(
        safe_payload,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(payload_bytes) <= MAX_AUDIT_PAYLOAD_BYTES:
        return safe_payload, None
    checksum = sha256(payload_bytes).hexdigest()
    evidence_id = uuid4()
    return {"content_ref": f"audit_payload://{evidence_id}", "checksum": checksum}, str(evidence_id)


@dataclass(frozen=True)
class AgentRunEnd:
    ended: bool
    outcome: str
    tokens_in: int | None
    tokens_out: int | None
    usage: dict[str, object]
    error_code: str | None


class MissionEntityRepository:
    def __init__(self, session: Session, tenant_id: UUID, app_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.app_id = app_id


class MissionEventStore(MissionEntityRepository):
    def append(
        self,
        mission_id: UUID,
        event_type: str,
        payload: dict[str, object],
        correlation_id: str,
        actor: ActorIdentity,
        actor_kind: str,
        redactor: Redactor,
    ) -> int:
        mission_row = self.session.execute(
            text(
                "SELECT mission_id FROM platform.mission WHERE mission_id = :mission_id FOR UPDATE"
            ),
            {"mission_id": mission_id},
        ).first()
        if mission_row is None:
            raise LookupError("mission not found")
        sequence_row = self.session.execute(
            text(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM platform.mission_event "
                "WHERE mission_id = :mission_id"
            ),
            {"mission_id": mission_id},
        ).scalar_one()
        safe_payload, overflow_evidence_id = prepare_audit_payload(payload, redactor)
        stored_payload: dict[str, object] = safe_payload
        if overflow_evidence_id is not None:
            evidence_id = UUID(overflow_evidence_id)
            payload_bytes = json.dumps(
                redactor.redact(payload),
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
            checksum = sha256(payload_bytes).hexdigest()
            content_ref = f"audit_payload://{evidence_id}"
            stored_payload = {"content_ref": content_ref}
            self.session.execute(
                text(
                    "INSERT INTO platform.evidence_item "
                    "(evidence_id, tenant_id, app_id, mission_id, label, source, locator, "
                    "checksum, content_ref, classification, provenance) "
                    "VALUES (:evidence_id, :tenant_id, :app_id, :mission_id, 'assumed', "
                    "'audit_event', :locator, :checksum, :content_ref, 'untrusted', "
                    "CAST(:provenance AS jsonb))"
                ),
                {
                    "evidence_id": evidence_id,
                    "tenant_id": self.tenant_id,
                    "app_id": self.app_id,
                    "mission_id": mission_id,
                    "locator": f"audit_payload:{evidence_id}",
                    "checksum": checksum,
                    "content_ref": content_ref,
                    "provenance": json.dumps({"disposition": "payload_overflow"}),
                },
            )
        self.session.execute(
            text(
                "INSERT INTO platform.mission_event "
                "(event_id, mission_id, tenant_id, app_id, sequence, event_type, payload, "
                "correlation_id, actor_issuer, actor, actor_kind) "
                "VALUES (gen_random_uuid(), :mission_id, :tenant_id, :app_id, :sequence, "
                ":event_type, CAST(:payload AS jsonb), :correlation_id, :actor_issuer, "
                ":actor, :actor_kind)"
            ),
            {
                "mission_id": mission_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
                "sequence": sequence_row,
                "event_type": event_type,
                "payload": json.dumps(stored_payload, separators=(",", ":"), sort_keys=True),
                "correlation_id": correlation_id,
                "actor_issuer": actor.issuer,
                "actor": actor.subject,
                "actor_kind": actor_kind,
            },
        )
        return int(sequence_row)


class AuditEventStore(MissionEntityRepository):
    def record(
        self,
        tenant_id: UUID,
        app_id: str,
        mission_id: UUID | None,
        action: str,
        target_id: str,
        correlation_id: str,
        actor: ActorIdentity,
        actor_kind: str,
        payload: dict[str, object],
        redactor: Redactor,
    ) -> None:
        try:
            AuditAction(action)
        except ValueError as exc:
            raise ValueError("unknown audit action") from exc
        _, overflow_evidence_id = prepare_audit_payload(payload, redactor)
        if overflow_evidence_id is not None:
            evidence_id = UUID(overflow_evidence_id)
            payload_bytes = json.dumps(
                redactor.redact(payload),
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
            checksum = sha256(payload_bytes).hexdigest()
            content_ref = f"audit_payload://{evidence_id}"
            self.session.execute(
                text(
                    "INSERT INTO platform.evidence_item "
                    "(evidence_id, tenant_id, app_id, mission_id, label, source, locator, "
                    "checksum, content_ref, classification, provenance) "
                    "VALUES (:evidence_id, :tenant_id, :app_id, :mission_id, 'assumed', "
                    "'audit_event', :locator, :checksum, :content_ref, 'untrusted', "
                    "CAST(:provenance AS jsonb))"
                ),
                {
                    "evidence_id": evidence_id,
                    "tenant_id": tenant_id,
                    "app_id": app_id,
                    "mission_id": mission_id,
                    "locator": f"audit_payload:{evidence_id}",
                    "checksum": checksum,
                    "content_ref": content_ref,
                    "provenance": json.dumps({"disposition": "payload_overflow"}),
                },
            )
        self.session.execute(
            text(
                "INSERT INTO platform.audit_event "
                "(id, tenant_id, app_id, mission_id, actor_subject, actor_issuer, actor_kind, "
                "action, target_id, correlation_id, occurred_at) "
                "VALUES (gen_random_uuid(), :tenant_id, :app_id, :mission_id, :actor_subject, "
                ":actor_issuer, :actor_kind, :action, :target_id, :correlation_id, now())"
            ),
            {
                "tenant_id": tenant_id,
                "app_id": app_id,
                "mission_id": mission_id,
                "actor_subject": actor.subject,
                "actor_issuer": actor.issuer,
                "actor_kind": actor_kind,
                "action": action,
                "target_id": target_id,
                "correlation_id": correlation_id,
            },
        )


class AgentRunRecorder(MissionEntityRepository):
    def insert(
        self,
        agent_run_id: UUID,
        mission_id: UUID,
        agent_name: str,
        agent_id: str,
        parent_run_id: UUID | None,
        task_id: UUID | None = None,
        model_profile: str | None = None,
        correlation_id: str | None = None,
    ) -> None:
        self.session.execute(
            text(
                "INSERT INTO platform.agent_run "
                "(agent_run_id, mission_id, tenant_id, app_id, task_id, agent_name, agent_id, "
                "model_profile, correlation_id, parent_run_id) "
                "VALUES (:agent_run_id, :mission_id, :tenant_id, :app_id, :task_id, "
                ":agent_name, :agent_id, :model_profile, :correlation_id, :parent_run_id)"
            ),
            {
                "agent_run_id": agent_run_id,
                "mission_id": mission_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
                "task_id": task_id,
                "agent_name": agent_name,
                "agent_id": agent_id,
                "model_profile": model_profile,
                "correlation_id": correlation_id,
                "parent_run_id": parent_run_id,
            },
        )

    def end(self, agent_run_id: UUID, end: AgentRunEnd) -> None:
        if not end.ended:
            raise ValueError("agent run must have ended")
        result = self.session.execute(
            text(
                "UPDATE platform.agent_run "
                "SET ended_at = now(), outcome = :outcome, tokens_in = :tokens_in, "
                "tokens_out = :tokens_out, usage = CAST(:usage AS jsonb), error_code = :error_code "
                "WHERE agent_run_id = :agent_run_id "
                "AND ended_at IS NULL"
            ),
            {
                "agent_run_id": agent_run_id,
                "outcome": end.outcome,
                "tokens_in": end.tokens_in,
                "tokens_out": end.tokens_out,
                "usage": json.dumps(end.usage),
                "error_code": end.error_code,
            },
        )
        rowcount = getattr(result, "rowcount", 0)
        if int(rowcount) != 1:
            raise RuntimeError("agent run end update was not applied exactly once")

    def mark_orphaned(self, mission_id: UUID) -> int:
        result = self.session.execute(
            text(
                "UPDATE platform.agent_run "
                "SET ended_at = now(), outcome = 'failed', error_code = 'agent_run_orphaned' "
                "WHERE mission_id = :mission_id AND ended_at IS NULL"
            ),
            {"mission_id": mission_id},
        )
        return int(getattr(result, "rowcount", 0))


class ToolInvocationRepository(MissionEntityRepository):
    def insert(self, mission_id: UUID, agent_run_id: UUID | None, row: dict[str, object]) -> None:
        self.session.execute(
            text(
                "INSERT INTO platform.tool_invocation "
                "(invocation_id, mission_id, tenant_id, app_id, agent_run_id, tool_name, "
                "tool_version, input_hash, redacted_input_summary, result_ref, status, "
                "error_code, duration_ms, correlation_id) "
                "VALUES (:invocation_id, :mission_id, :tenant_id, :app_id, :agent_run_id, "
                ":tool_name, :tool_version, :input_hash, :redacted_input_summary, "
                "CAST(:result_ref AS jsonb), :status, :error_code, :duration_ms, :correlation_id)"
            ),
            {
                "invocation_id": row.get("invocation_id") or uuid4(),
                "mission_id": mission_id,
                "tenant_id": self.tenant_id,
                "app_id": self.app_id,
                "agent_run_id": agent_run_id,
                "tool_name": row.get("tool_name"),
                "tool_version": row.get("tool_version"),
                "input_hash": row.get("input_hash"),
                "redacted_input_summary": row.get("redacted_input_summary"),
                "result_ref": json.dumps(row.get("result_ref")),
                "status": row.get("status"),
                "error_code": row.get("error_code"),
                "duration_ms": row.get("duration_ms", 0),
                "correlation_id": row.get("correlation_id"),
            },
        )


class ApprovalRepository(MissionEntityRepository):
    pass


class ActionIntentRepository(MissionEntityRepository):
    pass


class ActionReceiptRepository(MissionEntityRepository):
    pass


class EvidenceRepository(MissionEntityRepository):
    pass


class PolicyDecisionRepository(MissionEntityRepository):
    pass


class PolicyRuleRepository(MissionEntityRepository):
    """Read-only repository; no mutation methods are exposed."""


class VerificationRepository(MissionEntityRepository):
    pass


class RequiredRuleRepository(MissionEntityRepository):
    """Writes the ``mission_required_rule`` snapshot inside the caller's creation transaction."""

    def snapshot(self, mission_id: UUID, rules: tuple[RuleSpec, ...]) -> None:
        for rule in rules:
            self.session.execute(
                text(
                    "INSERT INTO platform.mission_required_rule "
                    "(mission_id, tenant_id, app_id, rule_id, required, verifier, expected) "
                    "VALUES (:mission_id, :tenant_id, :app_id, :rule_id, :required, :verifier, "
                    "CAST(:expected AS json)) ON CONFLICT (mission_id, rule_id) DO NOTHING"
                ),
                {
                    "mission_id": mission_id,
                    "tenant_id": self.tenant_id,
                    "app_id": self.app_id,
                    "rule_id": rule.rule_id,
                    "required": rule.required,
                    "verifier": rule.verifier,
                    "expected": json.dumps(rule.expected, default=str, sort_keys=True),
                },
            )
