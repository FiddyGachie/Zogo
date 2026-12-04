"""Pydantic models and deterministic identifiers for ZOGO Cloud."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import ClassVar
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CloudModel(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)


class EvidenceLabel(StrEnum):
    OBSERVED = "observed"
    REPORTED = "reported"
    INFERRED = "inferred"
    ASSUMED = "assumed"
    DISPUTED = "disputed"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"
    UNKNOWN = "unknown"


class FindingType(StrEnum):
    VULNERABLE_DEPENDENCY = "vulnerable_dependency"
    EXPOSED_SECRET = "exposed_secret"  # noqa: S105
    RISKY_WORKFLOW = "risky_workflow"
    CODE_WEAKNESS = "code_weakness"


class FindingStatus(StrEnum):
    OPEN = "open"
    ISSUE_OPENED = "issue_opened"
    PATCH_PROPOSED = "patch_proposed"
    RESOLVED_VERIFIED = "resolved_verified"


class AssetType(StrEnum):
    REPOSITORY = "repository"
    PACKAGE = "package"
    WORKFLOW = "workflow"
    CONFIG_FILE = "config_file"


class VulnerabilityKind(StrEnum):
    DEPENDENCY = "dependency"
    CODE = "code"


class IdentityType(StrEnum):
    CI_TOKEN = "ci_token"  # noqa: S105
    SECRET_REFERENCE = "secret_reference"  # noqa: S105
    LEAKED_CREDENTIAL = "leaked_credential"


class PrivilegeLevel(StrEnum):
    NONE = "none"
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


class PrivilegeBasis(StrEnum):
    DECLARED = "declared"
    ASSUMED = "assumed"


class ExposureType(StrEnum):
    PUBLIC_REPOSITORY = "public_repository"
    PRIVATE_REPOSITORY = "private_repository"
    VISIBILITY_UNKNOWN = "visibility_unknown"
    EXTERNAL_TRIGGER = "external_trigger"


class ObservationType(StrEnum):
    FILE_SKIPPED = "file_skipped"
    CONFIG_PARSE_FAILED = "config_parse_failed"
    MANIFEST_ENTRY_UNRESOLVED = "manifest_entry_unresolved"
    MANIFEST_UNSUPPORTED = "manifest_unsupported"
    LOCKFILE_VERSION_UNSUPPORTED = "lockfile_version_unsupported"
    SCAN_RECORD_UNMATCHED = "scan_record_unmatched"
    VERSION_COMPARISON_FAILED = "version_comparison_failed"
    WORKFLOW_TRIGGER = "workflow_trigger"
    SECRET_ALLOWLISTED = "secret_allowlisted"  # noqa: S105
    PATHS_TRUNCATED = "paths_truncated"
    REPOSITORY_SUMMARY = "repository_summary"


class GraphNodeType(StrEnum):
    EXPOSURE = "exposure"
    WORKFLOW = "workflow"
    IDENTITY = "identity"
    REPOSITORY = "repository"
    EXTERNAL_SYSTEM = "external_system"
    PACKAGE = "package"
    CONFIG_FILE = "config_file"


class GraphEdgeType(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"


class AttackPathType(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"


class RiskItemKind(StrEnum):
    PATH = "path"
    FINDING = "finding"


class RiskBand(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class LikelihoodBand(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    ELEVATED = "elevated"


class ConfidenceLabel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RemediationType(StrEnum):
    ISSUE_CREATION = "issue"
    PATCH_PROPOSAL = "patch"


class RemediationStatus(StrEnum):
    REQUESTED = "requested"
    APPLIED = "applied"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RedactionRecord(CloudModel):
    rule_id: str = Field(min_length=1, max_length=32)
    line: int = Field(ge=1)
    fingerprint: str = Field(min_length=12, max_length=64, pattern=r"^[0-9a-f]+$")


class ProvenanceRecord(CloudModel):
    provider_id: str = Field(min_length=1, max_length=64)
    repository_full_name: str = Field(min_length=1, max_length=255)
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    path: str = Field(min_length=1, max_length=2048)
    blob_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    retrieved_at: datetime
    rule_id: str = Field(min_length=1, max_length=32)
    redactions: list[RedactionRecord] = Field(default_factory=list)
    collector: str = Field(min_length=1, max_length=256)
    scan_import_id: UUID | None = None
    supporting_evidence_ids: list[UUID] = Field(default_factory=list)
    assumption_text: str | None = None
    working_tree: bool = False


def _require_evidence(value: object, code: str) -> object:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(code)
    return value


class EvidenceRef(CloudModel):
    evidence_id: UUID
    label: EvidenceLabel
    source: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_at: datetime
    provenance: ProvenanceRecord
    stale: bool = False
    excerpt: str = ""


class Snapshot(CloudModel):
    snapshot_id: UUID
    repository_id: UUID
    mission_id: UUID
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    as_of: datetime
    scan_import_ids: list[UUID] = Field(default_factory=list)
    catalog_version: str
    scoring_version: str
    working_tree_dirty: bool | None = None


class Finding(CloudModel):
    EVIDENCE_ERROR_CODE: ClassVar[str] = "finding_without_evidence"

    finding_id: UUID
    snapshot_id: UUID
    repository_id: UUID
    finding_type: FindingType
    rule_id: str = Field(min_length=1, max_length=32)
    catalog_version: str = "cloud-rules-v1"
    stable_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    severity: Severity
    title: str = Field(max_length=200)
    locator_key: str = Field(min_length=1)
    evidence_ids: list[UUID]
    asset_ids: list[UUID] = Field(default_factory=list)
    status: FindingStatus = FindingStatus.OPEN
    verification_mission_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def require_evidence(cls, value: object) -> object:
        if isinstance(value, dict):
            _require_evidence(value.get("evidence_ids"), cls.EVIDENCE_ERROR_CODE)
        return value


class Vulnerability(CloudModel):
    vulnerability_id: UUID
    snapshot_id: UUID
    scan_import_id: UUID
    kind: VulnerabilityKind
    source_id: str = Field(min_length=1, max_length=255)
    ecosystem: str | None = Field(default=None, max_length=64)
    package_name: str | None = Field(default=None, max_length=255)
    package_version: str | None = Field(default=None, max_length=128)
    severity: Severity
    score: Decimal | None = Field(default=None, ge=0, le=10)
    fixed_versions: list[str] = Field(default_factory=list)
    known_exploited: bool = False
    evidence_id: UUID


class RiskItem(CloudModel):
    risk_item_id: UUID
    snapshot_id: UUID
    kind: RiskItemKind
    path_id: UUID | None = None
    finding_id: UUID | None = None
    e: Decimal = Field(ge=0, le=1)
    x: Decimal = Field(ge=0, le=1)
    p: Decimal = Field(ge=0, le=1)
    c: Decimal = Field(ge=0, le=1)
    k: Decimal = Field(ge=0, le=1)
    f: Decimal = Field(ge=0, le=1)
    score: int = Field(ge=0, le=100)
    risk_band: RiskBand
    scoring_version: str = "cloud-risk-v1"
    evidence_ids: list[UUID]
    factor_sources: dict[str, object] = Field(default_factory=dict)
    weights: dict[str, Decimal] = Field(default_factory=dict)
    b: Decimal | None = None
    q: Decimal | None = None
    as_of: datetime | None = None
    rank: int | None = Field(default=None, ge=1)
    stable_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    template_explanation: str = ""
    model_explanation: str | None = None
    model_explanation_evidence_ids: list[UUID] | None = None

    @model_validator(mode="before")
    @classmethod
    def require_evidence(cls, value: object) -> object:
        if isinstance(value, dict):
            _require_evidence(value.get("evidence_ids"), "risk_item_without_evidence")
        return value

    @model_validator(mode="after")
    def validate_target(self) -> RiskItem:
        if self.kind == RiskItemKind.PATH:
            if self.path_id is None or self.finding_id is not None:
                raise ValueError("risk_item_target_invalid")
        elif self.finding_id is None or self.path_id is not None:
            raise ValueError("risk_item_target_invalid")
        return self


class Remediation(CloudModel):
    remediation_id: UUID
    finding_id: UUID
    repository_id: UUID
    mission_id: UUID
    remediation_type: RemediationType
    status: RemediationStatus = RemediationStatus.REQUESTED
    provider_reference: dict[str, object] | None = None


class Asset(CloudModel):
    asset_id: UUID
    snapshot_id: UUID
    asset_type: AssetType
    name: str = Field(max_length=500)
    locator: str = Field(max_length=2048)
    ecosystem: str | None = Field(default=None, max_length=64)
    version: str | None = Field(default=None, max_length=128)
    scope: str | None = Field(default=None, max_length=64)
    resolved: bool | None = None
    evidence_ids: list[UUID] = Field(min_length=1)


class Identity(CloudModel):
    identity_id: UUID
    snapshot_id: UUID
    identity_type: IdentityType
    label: str | None = Field(default=None, max_length=500)
    privilege_level: PrivilegeLevel
    privilege_basis: PrivilegeBasis
    asset_id: UUID | None = None
    evidence_ids: list[UUID] = Field(min_length=1)


class Exposure(CloudModel):
    exposure_id: UUID
    snapshot_id: UUID
    exposure_type: ExposureType
    asset_id: UUID | None = None
    evidence_ids: list[UUID] = Field(min_length=1)


class Observation(CloudModel):
    observation_id: UUID
    snapshot_id: UUID
    observation_type: ObservationType
    detail: dict[str, object] = Field(default_factory=dict, max_length=2048)
    observed_at: datetime | None = None
    evidence_ids: list[UUID] = Field(default_factory=list)


class Limitation(CloudModel):
    limitation_id: UUID
    snapshot_id: UUID
    code: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1)
    affected_ids: list[UUID] = Field(max_length=100)
    count: int = Field(ge=1)


class GraphNode(CloudModel):
    node_id: UUID
    snapshot_id: UUID
    node_type: GraphNodeType
    ref_id: UUID | None = None
    label: str = Field(max_length=500)
    evidence_ids: list[UUID] = Field(min_length=1)


class GraphEdge(CloudModel):
    RULE_IDS: ClassVar[frozenset[str]] = frozenset(
        {"AP-01", "AP-02", "AP-03", "AP-04", "AP-05", "AP-06"}
    )

    edge_id: UUID
    snapshot_id: UUID
    from_node_id: UUID
    to_node_id: UUID
    relation: str
    edge_type: GraphEdgeType
    rule_id: str
    evidence_ids: list[UUID]
    assumption_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def require_evidence(cls, value: object) -> object:
        if isinstance(value, dict):
            _require_evidence(value.get("evidence_ids"), "edge_without_evidence")
        return value

    @model_validator(mode="after")
    def validate_edge(self) -> GraphEdge:
        if self.rule_id not in self.RULE_IDS:
            raise ValueError("graph_edge_rule_invalid")
        has_assumptions = bool(self.assumption_ids)
        if (self.edge_type == GraphEdgeType.INFERRED) != has_assumptions:
            raise ValueError("graph_edge_assumptions_invalid")
        return self


class AttackPath(CloudModel):
    path_id: UUID
    snapshot_id: UUID
    path_type: AttackPathType
    length: int = Field(ge=1, le=10)
    edge_ids: list[UUID] = Field(min_length=1)
    risk_item_id: UUID | None = None

    @model_validator(mode="after")
    def validate_length(self) -> AttackPath:
        if self.length != len(self.edge_ids):
            raise ValueError("attack_path_length_mismatch")
        return self


class ForecastScenario(CloudModel):
    scenario_id: UUID
    snapshot_id: UUID
    path_id: UUID
    rank: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=500)
    time_horizon_days: int
    likelihood_band: LikelihoodBand
    confidence: Decimal = Field(ge=0, le=1)
    confidence_label: ConfidenceLabel
    evidence_ids: list[UUID]
    assumptions: list[str] = Field(min_length=1)
    recommended_controls: list[dict[str, object]]
    probabilistic_label: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def require_evidence(cls, value: object) -> object:
        if isinstance(value, dict):
            _require_evidence(value.get("evidence_ids"), "scenario_without_evidence")
        return value

    @model_validator(mode="after")
    def validate_horizon(self) -> ForecastScenario:
        if self.time_horizon_days not in {7, 30, 90}:
            raise ValueError("forecast_horizon_invalid")
        return self


ZOGO_CLOUD_NAMESPACE = UUID("f47ac10b-58cc-4372-a567-0e02b2c3d479")
FOUR_DECIMAL_PLACES = Decimal("0.0001")


def stable_key(repository_id: UUID, finding_type: str, rule_id: str, locator_key: str) -> str:
    body = {
        "repository_id": str(repository_id),
        "finding_type": finding_type,
        "rule_id": rule_id,
        "locator_key": locator_key,
    }
    canonical = json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def finding_id(snapshot_id: UUID, key: str) -> UUID:
    if len(key) != 64 or any(char not in "0123456789abcdef" for char in key):
        raise ValueError("stable_key_invalid")
    return uuid5(ZOGO_CLOUD_NAMESPACE, f"{snapshot_id}:{key}")


def quantize_decimal(value: Decimal) -> Decimal:
    try:
        if not value.is_finite():
            raise ValueError("decimal_not_finite")
        return value.quantize(FOUR_DECIMAL_PLACES, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("decimal_quantization_failed") from exc


CLOUD_TASK_ERROR_CODES = frozenset(
    {
        "assessment_commit_unresolved",
        "repository_too_large",
        "git_provider_rate_limited",
        "git_provider_unavailable",
        "evidence_provenance_missing",
        "finding_without_evidence",
        "edge_without_evidence",
        "risk_item_without_evidence",
        "scenario_without_evidence",
        "graph_scope_violation",
        "score_out_of_bounds",
        "tenant_scope_violation",
        "patch_already_stored",
        "fixture_checksum_mismatch",
        "issue_credential_missing",
        "issue_credential_ref_conflict",
        "issue_credential_unacceptable",
        "tool_input_invalid",
        "tool_disabled_selfcheck",
    }
)
