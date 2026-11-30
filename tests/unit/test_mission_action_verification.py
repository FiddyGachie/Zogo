"""Action, reconciliation, evidence and verification unit tests."""

from __future__ import annotations

from agent_runtime.tools.invoker_ports import DefinitiveAdapterError
from evidence.ingestion import parse_text
from mission_core.domain.identity import IdentityKey
from mission_core.services.action_executor import (
    PreExecutionContext,
    can_execute,
    classify_outcome,
)
from mission_core.services.evidence_service import (
    EvidenceCandidate,
    EvidenceLabel,
    admit_evidence,
    checksum_payload,
)
from mission_core.services.reconcile_cancel import cancel_decision
from mission_core.services.verification_engine import (
    VerificationRuleResult,
    aggregate,
    check_result,
)


def test_preexecution_gate_and_definitive_outcome() -> None:
    assert can_execute(
        PreExecutionContext(
            approved=True,
            membership_current=True,
            policy_allowed=True,
            hash_matches=True,
        )
    )
    assert not can_execute(
        PreExecutionContext(
            approved=False,
            membership_current=True,
            policy_allowed=True,
            hash_matches=True,
        )
    )
    assert classify_outcome(None, RuntimeError("timeout"), False).value == "unresolved"
    assert (
        classify_outcome(None, DefinitiveAdapterError("x"), False).value == "confirmed_not_applied"
    )
    assert classify_outcome(None, DefinitiveAdapterError("x"), True).value == "unresolved"


def test_cancel_requires_mission_actor_identity() -> None:
    alice_a = IdentityKey("issuer-a", "alice")
    alice_b = IdentityKey("issuer-b", "alice")
    assert cancel_decision("member", alice_a, alice_a, "running", False, True) == "accepted"
    assert cancel_decision("member", alice_a, alice_b, "running", False, True) == "forbidden"
    assert cancel_decision("admin", alice_a, alice_b, "running", False, False) == "cancelled"


def test_verification_truthfulness() -> None:
    passed = VerificationRuleResult("r1", True, "ok", "ok", evidence_observed=True)
    failed = VerificationRuleResult("r2", True, "bad", "ok", evidence_observed=True)
    assert check_result(passed) == "passed"
    assert aggregate([passed]) == "M10"
    assert aggregate([failed]) == "M11"
    assert aggregate([VerificationRuleResult("r3", True, None, "ok", skipped=True)]) == "M12"


def test_evidence_checksum_and_provenance() -> None:
    payload = b"observed value"
    candidate = EvidenceCandidate(
        EvidenceLabel.OBSERVED,
        "tool://source",
        "L1-L1",
        checksum_payload(payload),
        payload,
    )
    assert admit_evidence(candidate) == candidate


def test_text_and_csv_ingestion() -> None:
    assert parse_text(b"one\ntwo", "text/plain") == [("L1-L1", "one"), ("L2-L2", "two")]
    assert parse_text(b"a,b\n1,2", "text/csv")[1] == ("R2-R2", "1,2")
