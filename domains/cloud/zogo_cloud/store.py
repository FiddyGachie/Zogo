"""Tenant-scoped in-memory Cloud store for local and test vertical slices."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from threading import RLock
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict
from zogo_observability.redaction import Redactor

from .providers.full_names import (
    connection_key,
    connection_request_violations,
    resolve_provider_instance,
)
from .risk.scorer import score
from .settings import CloudSettings

if TYPE_CHECKING:
    from .providers.factory import ProviderFactory


class RepositoryRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_id: UUID
    provider_id: Literal["github", "gitlab", "local_fixture", "local_checkout"]
    provider_instance: str | None = None
    full_name: str
    credential_ref: str | None = None
    default_branch: str
    visibility: Literal["public", "private", "unknown"] = "unknown"
    criticality: Literal["low", "medium", "high", "critical"] = "medium"
    credential_check: dict[str, object]


class ScanImportRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    import_id: UUID
    repository_id: UUID
    format: Literal["sarif", "pip_audit", "npm_audit"]
    tool_name: str
    tool_version: str
    generated_at: str | None
    result_count: int
    object_key: str
    checksum: str


class FindingRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: UUID
    snapshot_id: UUID
    finding_type: Literal[
        "vulnerable_dependency",
        "exposed_secret",
        "risky_workflow",
        "code_weakness",
    ]
    rule_id: str
    severity: Literal["critical", "high", "medium", "low", "none", "unknown"]
    title: str
    locator_key: str
    evidence_ids: list[UUID]
    status: Literal["open", "issue_opened", "patch_proposed", "resolved_verified"] = "open"


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    snapshot_id: UUID
    label: Literal["observed", "reported", "inferred", "assumed", "disputed"]
    source: str
    locator: str
    checksum: str
    observed_at: str
    stale: bool = False
    excerpt: str = ""


class RiskRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_item_id: UUID
    snapshot_id: UUID
    finding_id: UUID
    factors: dict[str, str]
    factor_sources: dict[str, str]
    b: str
    q: str
    score: int
    risk_band: str
    scoring_version: str = "cloud-risk-v1"
    evidence_ids: list[UUID]
    rank: int


class RemediationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remediation_id: UUID
    finding_id: UUID
    remediation_type: Literal["issue", "patch"]
    status: Literal["requested", "pending_approval", "applied", "failed", "cancelled"]
    mission_id: UUID
    provider_reference: dict[str, object] | None = None
    approval_status: Literal["pending", "approved", "denied", "expired"] = "pending"
    approved_by: str | None = None


@dataclass
class CloudStore:
    _repositories: dict[tuple[str, str, UUID], RepositoryRecord] = field(default_factory=dict)
    _imports: dict[tuple[str, str, UUID], ScanImportRecord] = field(default_factory=dict)
    _findings: dict[tuple[str, str, UUID], FindingRecord] = field(default_factory=dict)
    _evidence: dict[tuple[str, str, UUID], EvidenceRecord] = field(default_factory=dict)
    _risks: dict[tuple[str, str, UUID], RiskRecord] = field(default_factory=dict)
    _remediations: dict[tuple[str, str, UUID], RemediationRecord] = field(default_factory=dict)
    _import_payloads: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    _snapshot_ids: dict[tuple[str, str, UUID], UUID] = field(default_factory=dict)
    # Snapshot.working_tree_dirty (R30.9). Future migration: nullable boolean column
    # `working_tree_dirty` on the cloud snapshot table, NULL for providers other than
    # `local_checkout` and for an undetermined state; no path or count is stored.
    _working_tree_dirty: dict[tuple[str, str, UUID], bool | None] = field(default_factory=dict)
    _remediation_idempotency: dict[tuple[str, str, str], RemediationRecord] = field(
        default_factory=dict
    )
    _assessment_idempotency: dict[tuple[str, str, str], dict[str, object]] = field(
        default_factory=dict
    )
    # TODO(DB phase): this in-memory list stands in for the durable ``audit_event`` table. The
    # in-memory store has no audit sink of the platform, so Cloud Audit_Event payloads (for
    # example ``credential_check_changed``) are kept here, per tenant, until the repository
    # layer writes them in the same transaction as the change they describe.
    _audit_events: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    _lock: RLock = field(default_factory=RLock)
    settings: CloudSettings | None = None
    redactor: Redactor = field(default_factory=Redactor, repr=False)
    # The provider factory is injected by the route module (or by a test with a stub transport).
    provider_factory: ProviderFactory | None = field(default=None, repr=False)

    def scope(self, tenant_id: UUID, app_id: str) -> tuple[str, str]:
        if app_id != "cloud":
            raise KeyError("not_found")
        return str(tenant_id), app_id

    def record_audit_event(
        self, tenant_id: UUID, payload: dict[str, object], *, correlation_id: str
    ) -> None:
        """Keep one Audit_Event payload for the tenant (see the TODO on ``_audit_events``)."""
        event = {**payload, "correlation_id": correlation_id}
        with self._lock:
            self._audit_events.append((str(tenant_id), event))

    def audit_events(self, tenant_id: UUID) -> list[dict[str, object]]:
        with self._lock:
            return [dict(event) for tenant, event in self._audit_events if tenant == str(tenant_id)]

    def update_credential_check(
        self, tenant_id: UUID, repository_id: UUID, credential_check: dict[str, object]
    ) -> RepositoryRecord:
        row = self.repository(tenant_id, repository_id)
        updated = row.model_copy(update={"credential_check": credential_check})
        with self._lock:
            self._repositories[(str(tenant_id), "cloud", repository_id)] = updated
        return updated

    def add_repository(
        self,
        tenant_id: UUID,
        data: dict[str, object],
        *,
        correlation_id: str,
        credential_check: dict[str, object] | None = None,
        visibility: Literal["public", "private", "unknown"] = "unknown",
    ) -> RepositoryRecord:
        key_scope = self.scope(tenant_id, "cloud")
        full_name = str(data["full_name"])
        provider_value = data["provider_id"]
        if provider_value == "github":
            provider_id: Literal["github", "gitlab", "local_fixture", "local_checkout"] = "github"
        elif provider_value == "gitlab":
            provider_id = "gitlab"
        elif provider_value == "local_fixture":
            provider_id = "local_fixture"
        elif provider_value == "local_checkout":
            provider_id = "local_checkout"
        else:
            raise ValueError("provider_unsupported")
        instance_value = data.get("provider_instance")
        credential_value = data.get("credential_ref")
        attestation_value = data.get("read_only_attestation")
        labels = [item.label for item in self.settings.gitlab_instances] if self.settings else []
        if connection_request_violations(
            provider_id=provider_id,
            provider_instance=None if instance_value is None else str(instance_value),
            full_name=full_name,
            credential_ref=None if credential_value is None else str(credential_value),
            read_only_attestation=None if attestation_value is None else bool(attestation_value),
            allowed_labels=labels,
        ):
            raise ValueError("validation_error")
        provider_instance = resolve_provider_instance(
            provider_id, None if instance_value is None else str(instance_value), labels
        )
        criticality_value = data.get("criticality", "medium")
        if criticality_value == "low":
            criticality: Literal["low", "medium", "high", "critical"] = "low"
        elif criticality_value == "medium":
            criticality = "medium"
        elif criticality_value == "high":
            criticality = "high"
        elif criticality_value == "critical":
            criticality = "critical"
        else:
            raise ValueError("validation_error")
        new_key = connection_key(provider_id, provider_instance, full_name)
        for key, row in self._repositories.items():
            if key[:2] == key_scope:
                if connection_key(row.provider_id, row.provider_instance, row.full_name) == new_key:
                    raise ValueError("repository_already_connected")
        if credential_check is None:
            credential_check = (
                {
                    "result": "not_applicable_local",
                    "method": "none",
                    "scopes": [],
                    "checked_at": datetime.now(UTC).isoformat(),
                }
                if provider_id == "local_checkout"
                else {"result": "scope_undetectable_attested", "attested": True}
            )
        row = RepositoryRecord(
            repository_id=uuid4(),
            provider_id=provider_id,
            provider_instance=provider_instance,
            full_name=full_name,
            credential_ref=None if credential_value is None else str(credential_value),
            default_branch=str(data.get("default_branch", "main")),
            visibility=visibility,
            criticality=criticality,
            credential_check=credential_check,
        )
        with self._lock:
            self._repositories[key_scope + (row.repository_id,)] = row
        return row

    def repositories(self, tenant_id: UUID) -> list[RepositoryRecord]:
        key_scope = self.scope(tenant_id, "cloud")
        with self._lock:
            return [row for key, row in self._repositories.items() if key[:2] == key_scope]

    def repository(self, tenant_id: UUID, repository_id: UUID) -> RepositoryRecord:
        key = (str(tenant_id), "cloud", repository_id)
        with self._lock:
            row = self._repositories.get(key)
        if row is None:
            raise KeyError("not_found")
        return row

    def update_criticality(
        self, tenant_id: UUID, repository_id: UUID, criticality: str
    ) -> RepositoryRecord:
        row = self.repository(tenant_id, repository_id)
        if criticality not in ("low", "medium", "high", "critical"):
            raise ValueError("validation_error")
        updated = row.model_copy(update={"criticality": criticality})
        with self._lock:
            self._repositories[(str(tenant_id), "cloud", repository_id)] = updated
        return updated

    def add_scan_import(
        self,
        tenant_id: UUID,
        repository_id: UUID,
        format_name: str,
        payload: dict[str, Any],
        uploader_issuer: str,
        uploader_subject: str,
    ) -> ScanImportRecord:
        self.repository(tenant_id, repository_id)
        if format_name not in ("sarif", "pip_audit", "npm_audit"):
            raise ValueError("scan_format_unsupported")
        format_name = cast(Literal["sarif", "pip_audit", "npm_audit"], format_name)
        redacted_payload = self.redactor.redact(payload)
        if not isinstance(redacted_payload, dict):
            raise ValueError("scan_import_invalid")
        payload = redacted_payload
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8"
        )
        checksum = hashlib.sha256(raw).hexdigest()
        if format_name == "sarif":
            count = sum(
                len(run.get("results", []))
                for run in payload.get("runs", [])
                if isinstance(run, dict)
            )
            tool_name = "SARIF"
            tool_version = str(payload.get("version", "2.1.0"))
            if payload.get("version") != "2.1.0":
                raise ValueError("scan_import_invalid")
        elif format_name == "pip_audit":
            count = sum(
                len(dep.get("vulns", []))
                for dep in payload.get("dependencies", [])
                if isinstance(dep, dict)
            )
            tool_name = "pip-audit"
            tool_version = "imported"
        else:
            count = len(payload.get("vulnerabilities", {}))
            tool_name = "npm audit"
            tool_version = str(payload.get("auditReportVersion", 2))
            if payload.get("auditReportVersion") != 2:
                raise ValueError("scan_import_invalid")
        row = ScanImportRecord(
            import_id=uuid4(),
            repository_id=repository_id,
            format=format_name,
            tool_name=tool_name,
            tool_version=tool_version,
            generated_at=None,
            result_count=count,
            object_key=f"cloud/{tenant_id}/scan-imports/{uuid4()}",
            checksum=checksum,
        )
        with self._lock:
            self._imports[(str(tenant_id), "cloud", row.import_id)] = row
            self._import_payloads[row.import_id] = payload
        return row

    def scan_imports(self, tenant_id: UUID, repository_id: UUID) -> list[ScanImportRecord]:
        self.repository(tenant_id, repository_id)
        with self._lock:
            return [
                row
                for (tenant, app, _), row in self._imports.items()
                if tenant == str(tenant_id)
                and app == "cloud"
                and row.repository_id == repository_id
            ]

    def create_assessment(
        self,
        tenant_id: UUID,
        repository_id: UUID,
        scan_import_ids: list[UUID],
        idempotency_key: str | None = None,
    ) -> dict[str, object]:
        if idempotency_key:
            replay = self._assessment_idempotency.get((str(tenant_id), "cloud", idempotency_key))
            if replay is not None:
                return dict(replay)
        self.repository(tenant_id, repository_id)
        snapshot_id = uuid4()
        with self._lock:
            self._snapshot_ids[(str(tenant_id), "cloud", uuid4())] = snapshot_id
        evidence_ids: list[UUID] = []
        findings: list[FindingRecord] = []
        for import_id in scan_import_ids:
            import_row = self._imports.get((str(tenant_id), "cloud", import_id))
            if import_row is None or import_row.repository_id != repository_id:
                raise KeyError("not_found")
            payload = self._import_payloads[import_id]
            if import_row.format == "pip_audit":
                for dep_index, dependency in enumerate(payload.get("dependencies", [])):
                    if not isinstance(dependency, dict):
                        continue
                    for vuln_index, vuln in enumerate(dependency.get("vulns", [])):
                        evidence_id = uuid4()
                        evidence = EvidenceRecord(
                            evidence_id=evidence_id,
                            snapshot_id=snapshot_id,
                            label="reported",
                            source=f"{import_row.tool_name} {import_row.tool_version}",
                            locator=f"dependencies[{dep_index}].vulns[{vuln_index}]",
                            checksum=import_row.checksum,
                            observed_at="1970-01-01T00:00:00Z",
                            excerpt=str(vuln.get("id", "unknown vulnerability")),
                        )
                        evidence_ids.append(evidence_id)
                        finding = FindingRecord(
                            finding_id=uuid4(),
                            snapshot_id=snapshot_id,
                            finding_type="vulnerable_dependency",
                            rule_id="DEP-01",
                            severity="unknown",
                            title=f"Dependency vulnerability {vuln.get('id', 'unknown')}",
                            locator_key=f"{dependency.get('name', 'unknown')}@{dependency.get('version', 'unknown')}",  # noqa: E501
                            evidence_ids=[evidence_id],
                        )
                        findings.append(finding)
                        with self._lock:
                            self._evidence[(str(tenant_id), "cloud", evidence_id)] = evidence
            elif import_row.format == "npm_audit":
                for name, vuln in payload.get("vulnerabilities", {}).items():
                    if not isinstance(vuln, dict):
                        continue
                    evidence_id = uuid4()
                    evidence = EvidenceRecord(
                        evidence_id=evidence_id,
                        snapshot_id=snapshot_id,
                        label="reported",
                        source=f"{import_row.tool_name} {import_row.tool_version}",
                        locator=f"vulnerabilities.{name}",
                        checksum=import_row.checksum,
                        observed_at="1970-01-01T00:00:00Z",
                        excerpt=str(vuln.get("name", name)),
                    )
                    evidence_ids.append(evidence_id)
                    severity = str(vuln.get("severity", "unknown"))
                    if severity not in ("critical", "high", "medium", "low", "none", "unknown"):
                        severity = "unknown"
                    severity = cast(
                        Literal["critical", "high", "medium", "low", "none", "unknown"],
                        severity,
                    )
                    finding = FindingRecord(
                        finding_id=uuid4(),
                        snapshot_id=snapshot_id,
                        finding_type="vulnerable_dependency",
                        rule_id="DEP-01",
                        severity=severity,
                        title=f"Dependency vulnerability in {name}",
                        locator_key=f"npm:{name}",
                        evidence_ids=[evidence_id],
                    )
                    findings.append(finding)
                    with self._lock:
                        self._evidence[(str(tenant_id), "cloud", evidence_id)] = evidence
            else:
                for run_index, run in enumerate(payload.get("runs", [])):
                    if not isinstance(run, dict):
                        continue
                    for result_index, result in enumerate(run.get("results", [])):
                        evidence_id = uuid4()
                        evidence = EvidenceRecord(
                            evidence_id=evidence_id,
                            snapshot_id=snapshot_id,
                            label="reported",
                            source=f"{import_row.tool_name} {import_row.tool_version}",
                            locator=f"runs[{run_index}].results[{result_index}]",
                            checksum=import_row.checksum,
                            observed_at="1970-01-01T00:00:00Z",
                            excerpt=str(result.get("message", {}).get("text", ""))[:4000],
                        )
                        evidence_ids.append(evidence_id)
                        rule_id = str(
                            result.get("ruleId") or result.get("rule", {}).get("id") or "CODE-01"
                        )
                        finding = FindingRecord(
                            finding_id=uuid4(),
                            snapshot_id=snapshot_id,
                            finding_type="code_weakness",
                            rule_id=rule_id,
                            severity="unknown",
                            title=f"Imported code weakness {rule_id}",
                            locator_key=rule_id,
                            evidence_ids=[evidence_id],
                        )
                        findings.append(finding)
                        with self._lock:
                            self._evidence[(str(tenant_id), "cloud", evidence_id)] = evidence
        with self._lock:
            for finding in findings:
                self._findings[(str(tenant_id), "cloud", finding.finding_id)] = finding
            ranked = sorted(
                findings,
                key=lambda item: (
                    -{
                        "critical": 100,
                        "high": 75,
                        "medium": 50,
                        "low": 25,
                        "none": 5,
                        "unknown": 20,
                    }[item.severity],
                    item.finding_id.hex,
                ),
            )
            for rank, finding in enumerate(ranked, start=1):
                severity_value = {
                    "critical": Decimal("0.9500"),
                    "high": Decimal("0.8000"),
                    "medium": Decimal("0.5500"),
                    "low": Decimal("0.2000"),
                    "none": Decimal("0.0000"),
                    "unknown": Decimal("0.5000"),
                }[finding.severity]
                _, _, final, band = score(
                    Decimal("0.3000"),
                    severity_value,
                    Decimal("0.2500"),
                    Decimal("0.5000"),
                    Decimal("0.8000"),
                    Decimal("1.0000"),
                )
                risk = RiskRecord(
                    risk_item_id=uuid4(),
                    snapshot_id=snapshot_id,
                    finding_id=finding.finding_id,
                    factors={
                        "exposure": "0.3000",
                        "exploitability": str(severity_value),
                        "privilege": "0.2500",
                        "criticality": "0.5000",
                        "confidence": "0.8000",
                        "freshness": "1.0000",
                    },
                    factor_sources={
                        "exposure": "evidence",
                        "exploitability": "scan_record",
                        "privilege": "evidence",
                        "criticality": "operator_setting",
                        "confidence": "evidence",
                        "freshness": "evidence",
                    },
                    b=str(
                        score(
                            Decimal("0.3000"),
                            severity_value,
                            Decimal("0.2500"),
                            Decimal("0.5000"),
                            Decimal("0.8000"),
                            Decimal("1.0000"),
                        )[0]
                    ),
                    q=str(
                        score(
                            Decimal("0.3000"),
                            severity_value,
                            Decimal("0.2500"),
                            Decimal("0.5000"),
                            Decimal("0.8000"),
                            Decimal("1.0000"),
                        )[1]
                    ),
                    score=final,
                    risk_band=band,
                    evidence_ids=finding.evidence_ids,
                    rank=rank,
                )
                self._risks[(str(tenant_id), "cloud", risk.risk_item_id)] = risk
        assessment_id = uuid4()
        result = {
            "assessment_id": assessment_id,
            "snapshot_id": snapshot_id,
            "state": "succeeded",
            "finding_count": len(findings),
            "finding_ids": [str(row.finding_id) for row in findings],
        }
        if idempotency_key:
            self._assessment_idempotency[(str(tenant_id), "cloud", idempotency_key)] = dict(result)
        return result

    def set_working_tree_dirty(
        self, tenant_id: UUID, snapshot_id: UUID, dirty: bool | None
    ) -> None:
        """Record ``Snapshot.working_tree_dirty`` for a ``local_checkout`` assessment."""
        with self._lock:
            self._working_tree_dirty[(str(tenant_id), "cloud", snapshot_id)] = dirty

    def working_tree_dirty(self, tenant_id: UUID, snapshot_id: UUID) -> bool | None:
        with self._lock:
            key = (str(tenant_id), "cloud", snapshot_id)
            if key not in self._working_tree_dirty:
                raise KeyError("not_found")
            return self._working_tree_dirty[key]

    def findings(self, tenant_id: UUID) -> list[FindingRecord]:
        with self._lock:
            return [
                row
                for (tenant, app, _), row in self._findings.items()
                if tenant == str(tenant_id) and app == "cloud"
            ]

    def finding(self, tenant_id: UUID, finding_id: UUID) -> FindingRecord:
        with self._lock:
            row = self._findings.get((str(tenant_id), "cloud", finding_id))
        if row is None:
            raise KeyError("not_found")
        return row

    def risks(self, tenant_id: UUID) -> list[RiskRecord]:
        with self._lock:
            return sorted(
                [
                    row
                    for (tenant, app, _), row in self._risks.items()
                    if tenant == str(tenant_id) and app == "cloud"
                ],
                key=lambda row: (row.rank, row.risk_item_id.hex),
            )

    def evidence(self, tenant_id: UUID, evidence_ids: list[UUID]) -> list[EvidenceRecord]:
        with self._lock:
            return [
                self._evidence[(str(tenant_id), "cloud", evidence_id)]
                for evidence_id in evidence_ids
                if (str(tenant_id), "cloud", evidence_id) in self._evidence
            ]

    def create_remediation(
        self,
        tenant_id: UUID,
        finding_id: UUID,
        remediation_type: str,
        actor_issuer: str,
        actor_subject: str,
        idempotency_key: str | None = None,
    ) -> RemediationRecord:
        finding = self.finding(tenant_id, finding_id)
        if idempotency_key:
            replay_key = (str(tenant_id), "cloud", idempotency_key)
            with self._lock:
                replay = self._remediation_idempotency.get(replay_key)
            if replay is not None:
                if replay.finding_id != finding_id or replay.remediation_type != remediation_type:
                    raise ValueError("idempotency_key_conflict")
                return replay
        if remediation_type not in ("issue", "patch"):
            raise ValueError("patch_not_supported_for_finding")
        remediation_type = cast(Literal["issue", "patch"], remediation_type)
        if remediation_type == "issue" and self.settings is not None:
            if not getattr(self.settings, "issue_credential_ref", None):
                raise ValueError("remediation_disabled")
        if remediation_type == "patch" and finding.finding_type != "vulnerable_dependency":
            raise ValueError("patch_not_supported_for_finding")
        with self._lock:
            for row in self._remediations.values():
                if row.finding_id == finding_id and row.remediation_type == remediation_type:
                    if row.status in ("requested", "pending_approval"):
                        raise ValueError("remediation_already_requested")
        row = RemediationRecord(
            remediation_id=uuid4(),
            finding_id=finding_id,
            remediation_type=remediation_type,
            status="pending_approval",
            mission_id=uuid4(),
        )
        with self._lock:
            self._remediations[(str(tenant_id), "cloud", row.remediation_id)] = row
            if idempotency_key:
                self._remediation_idempotency[(str(tenant_id), "cloud", idempotency_key)] = row
        return row

    def remediation(self, tenant_id: UUID, remediation_id: UUID) -> RemediationRecord:
        with self._lock:
            row = self._remediations.get((str(tenant_id), "cloud", remediation_id))
        if row is None:
            raise KeyError("not_found")
        return row

    def remediation_for_key(
        self,
        tenant_id: UUID,
        idempotency_key: str,
    ) -> RemediationRecord | None:
        with self._lock:
            return self._remediation_idempotency.get((str(tenant_id), "cloud", idempotency_key))

    def approve_remediation(
        self,
        tenant_id: UUID,
        remediation_id: UUID,
        approver_issuer: str,
        approver_subject: str,
    ) -> RemediationRecord:
        self.remediation(tenant_id, remediation_id)
        raise ValueError("remediation_policy_misconfigured")
