from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError
from zogo_cloud.models import (
    CLOUD_TASK_ERROR_CODES,
    Finding,
    ForecastScenario,
    GraphEdge,
    ProvenanceRecord,
    RiskItem,
    finding_id,
    quantize_decimal,
    stable_key,
)
from zogo_cloud.rules.engine import evaluate_rules

TENANT_REPO = UUID("a18f2912-8e98-4cc9-8a09-e8fb9e5e3d31")
SNAPSHOT = UUID("e8a7a48b-49df-478a-80c4-f5651155bfe2")
MISSION = UUID("d281896a-d087-4f4a-af74-c3e8b44fab3d")
EVIDENCE = UUID("a4c13b52-2d19-4dfb-9693-7dca39b8d36e")


def _finding_payload(evidence_ids: list[UUID]) -> dict[str, object]:
    return {
        "finding_id": UUID("af74980e-b9e6-40b5-a8ae-a2cfcccb7391"),
        "snapshot_id": SNAPSHOT,
        "repository_id": TENANT_REPO,
        "finding_type": "vulnerable_dependency",
        "rule_id": "DEP-01",
        "stable_key": "a" * 64,
        "severity": "high",
        "title": "Imported dependency vulnerability",
        "locator_key": "requirements.txt#flask",
        "evidence_ids": evidence_ids,
    }


def test_stable_identifiers_are_repository_and_snapshot_scoped() -> None:
    key = stable_key(TENANT_REPO, "vulnerable_dependency", "DEP-01", "requirements.txt#flask")
    assert key == stable_key(
        TENANT_REPO, "vulnerable_dependency", "DEP-01", "requirements.txt#flask"
    )
    assert key != stable_key(SNAPSHOT, "vulnerable_dependency", "DEP-01", "requirements.txt#flask")
    assert finding_id(SNAPSHOT, key) == finding_id(SNAPSHOT, key)
    assert finding_id(SNAPSHOT, key) != finding_id(MISSION, key)


def test_rule_evaluation_uses_the_supplied_repository_for_stable_keys() -> None:
    draft = evaluate_rules(
        [],
        workflow_rules=[("WF-01", ".github/workflows/ci.yml", EVIDENCE)],
        repository_id=TENANT_REPO,
    )[0]
    assert draft.stable_key == stable_key(
        TENANT_REPO, "risky_workflow", "WF-01", ".github/workflows/ci.yml"
    )
    with pytest.raises(TypeError):
        evaluate_rules([])


def test_finding_rejects_empty_evidence_with_domain_error_code() -> None:
    with pytest.raises(ValidationError, match="finding_without_evidence"):
        Finding.model_validate(_finding_payload([]))


def test_other_required_evidence_models_return_specific_error_codes() -> None:
    empty_evidence = []
    with pytest.raises(ValidationError, match="edge_without_evidence"):
        GraphEdge.model_validate(
            {
                "edge_id": MISSION,
                "snapshot_id": SNAPSHOT,
                "from_node_id": TENANT_REPO,
                "to_node_id": EVIDENCE,
                "relation": "has",
                "edge_type": "observed",
                "rule_id": "AP-01",
                "evidence_ids": empty_evidence,
            }
        )
    risk_item = {
        "risk_item_id": MISSION,
        "snapshot_id": SNAPSHOT,
        "kind": "finding",
        "finding_id": TENANT_REPO,
        "e": Decimal("0.5"),
        "x": Decimal("0.5"),
        "p": Decimal("0.5"),
        "c": Decimal("0.5"),
        "k": Decimal("0.5"),
        "f": Decimal("0.5"),
        "score": 25,
        "risk_band": "low",
        "evidence_ids": empty_evidence,
    }
    with pytest.raises(ValidationError, match="risk_item_without_evidence"):
        RiskItem.model_validate(risk_item)
    with pytest.raises(ValidationError, match="scenario_without_evidence"):
        ForecastScenario.model_validate(
            {
                "scenario_id": MISSION,
                "snapshot_id": SNAPSHOT,
                "path_id": TENANT_REPO,
                "rank": 1,
                "title": "Illustrative scenario",
                "time_horizon_days": 30,
                "likelihood_band": "moderate",
                "confidence": Decimal("0.5"),
                "confidence_label": "medium",
                "evidence_ids": empty_evidence,
                "assumptions": ["The imported observation is current."],
                "recommended_controls": [],
                "probabilistic_label": "Ordinal scenario, not a prediction",
            }
        )


def test_provenance_requires_source_lineage_and_rejects_unknown_fields() -> None:
    provenance = ProvenanceRecord.model_validate(
        {
            "provider_id": "github",
            "repository_full_name": "example/project",
            "commit_sha": "a" * 40,
            "path": "requirements.txt",
            "blob_sha": "b" * 40,
            "retrieved_at": datetime(2026, 1, 1, tzinfo=UTC),
            "rule_id": "DEP-01",
            "redactions": [],
            "collector": "invocation:42",
        }
    )
    assert provenance.repository_full_name == "example/project"
    with pytest.raises(ValidationError):
        ProvenanceRecord.model_validate(
            {
                "provider_id": "github",
                "repository_full_name": "example/project",
                "commit_sha": "a" * 40,
                "path": "requirements.txt",
                "blob_sha": "b" * 40,
                "retrieved_at": datetime.now(UTC),
                "rule_id": "DEP-01",
                "collector": "invocation:42",
                "secret_value": "must-not-be-accepted",
            }
        )


def test_decimal_quantization_uses_four_places_half_up_and_rejects_infinity() -> None:
    assert quantize_decimal(Decimal("0.12345")) == Decimal("0.1235")
    assert quantize_decimal(Decimal("0.12344")) == Decimal("0.1234")
    with pytest.raises(ValueError, match="decimal_not_finite"):
        quantize_decimal(Decimal("Infinity"))


def test_task_error_codes_include_required_validation_errors() -> None:
    assert {
        "evidence_provenance_missing",
        "finding_without_evidence",
        "edge_without_evidence",
        "risk_item_without_evidence",
        "scenario_without_evidence",
    } <= CLOUD_TASK_ERROR_CODES
