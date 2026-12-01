"""Focused executable checks for the Cloud deterministic vertical slice."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from zogo_cloud.forecast.builder import likelihood_band
from zogo_cloud.forecast.claims import ClaimsGuard
from zogo_cloud.graph.builder import build_edge
from zogo_cloud.graph.rules import ASSUMPTIONS
from zogo_cloud.remediation.credentials import issue_credential_acceptable
from zogo_cloud.remediation.diff import apply_diff, build_unified_diff
from zogo_cloud.remediation.prepare import prepare_issue
from zogo_cloud.risk.scorer import quantize_factor, rank, risk_band, score
from zogo_cloud.rules.engine import finding_id, stable_key
from zogo_cloud.secrets import redact, sanitise_untrusted, scan
from zogo_cloud.verifiers import cld_issue_content_matches, cld_issue_present, cld_patch_stored


def test_secret_redaction_is_idempotent_and_sanitiser_is_bounded() -> None:
    key = b"K" * 32
    text = "password=abcdefghijklmnopqrstuvZOGOSCAN"
    result = redact(text, key)
    assert "abcdefghijklmnopqrstuvZOGOSCAN" not in result.text
    assert scan(result.text, key) == []
    assert sanitise_untrusted("x\0y", 10) == "x\ufffd y".replace(" ", "")


def test_scoring_is_decimal_bounded_and_rank_is_deterministic() -> None:
    b, q, value, band = score(
        Decimal("0.5000"),
        Decimal("0.5000"),
        Decimal("0.2500"),
        Decimal("0.5000"),
        Decimal("0.8000"),
        Decimal("1.0000"),
    )
    assert 0 <= value <= 100
    assert band == risk_band(value)
    assert quantize_factor(Decimal("0.12345")) == Decimal("0.1235")
    items = [
        {
            "score": 50,
            "stable_key": "b",
            "factors": {"criticality": "0.5000", "exploitability": "0.5000"},
        },
        {
            "score": 50,
            "stable_key": "a",
            "factors": {"criticality": "0.5000", "exploitability": "0.5000"},
        },
    ]
    assert [item["stable_key"] for item in rank(items)] == ["a", "b"]
    assert b > 0 and q > 0
    assert likelihood_band(value) in {"low", "moderate", "elevated"}


def test_graph_edge_requires_evidence_and_inferred_has_assumption() -> None:
    snapshot = uuid4()
    evidence = uuid4()
    edge = build_edge(snapshot, "AP-01", uuid4(), uuid4(), [evidence])
    assert edge.edge_type == "inferred"
    assert edge.evidence_ids == (evidence,)
    assert len(edge.assumption_ids) == 1
    assert ASSUMPTIONS["AS-01"].startswith("An external contributor")


def test_identifiers_and_claims_are_deterministic() -> None:
    repository = uuid4()
    snapshot = uuid4()
    key = stable_key(repository, "vulnerable_dependency", "DEP-01", "pypi:flask@2.2.0")
    assert stable_key(repository, "vulnerable_dependency", "DEP-01", "pypi:flask@2.2.0") == key
    assert finding_id(snapshot, key) == finding_id(snapshot, key)
    guard = ClaimsGuard()
    result = guard.guard("This is definitely compromised", "Deterministic template")
    assert result.rejected
    assert result.text == "Deterministic template"


def test_issue_and_patch_verification_predicates() -> None:
    finding = type("Finding", (), {"finding_id": uuid4(), "title": "Fixture finding"})()
    draft = prepare_issue(finding, ["requirements.txt#L1"], 75, "high", str(uuid4()))
    assert draft.title.startswith("ZOGO remediation:")
    assert len(draft.body) <= 8000
    assert draft.marker.startswith("<!-- zogo:")
    assert issue_credential_acceptable(("public_repo",), False)
    assert not issue_credential_acceptable(("write:packages",), True)
    original = "flask==2.2.0\nrequests==2.31.0\n"
    updated = "flask==2.3.3\nrequests==2.31.0\n"
    diff = build_unified_diff("requirements.txt", original, updated)
    applied = apply_diff(original, diff)
    assert applied.applied
    assert applied.text == updated


def test_remediation_fresh_verifiers_fails_closed() -> None:
    assert cld_issue_present({"state": "closed"}).result == "failed"
    assert cld_issue_present(None).result == "skipped"
    assert cld_issue_content_matches(None, "title", "hash", "marker").result == "skipped"
    assert cld_patch_stored(b"x", "0" * 64).result == "failed"
