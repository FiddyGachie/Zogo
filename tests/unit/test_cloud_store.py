"""Focused tests for the Cloud local adapter's tenant and app boundaries."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from zogo_api.errors import ApiError
from zogo_cloud.routes import ApprovalRequest, build_router
from zogo_cloud.store import CloudStore, FindingRecord
from zogo_observability.redaction import Redactor


def _repository(provider_id: str = "local_fixture", criticality: str = "medium") -> dict[str, object]:
    return {
        "provider_id": provider_id,
        "full_name": "demo/project",
        "credential_ref": "ZOGO_CLOUD_READ_TOKEN",
        "default_branch": "main",
        "criticality": criticality,
    }


def test_repository_rows_are_isolated_by_tenant_and_cloud_app() -> None:
    store = CloudStore()
    tenant_a = uuid4()
    tenant_b = uuid4()
    repository = store.add_repository(tenant_a, _repository(), correlation_id="corr-a")

    assert store.repositories(tenant_a) == [repository]
    assert store.repositories(tenant_b) == []
    with pytest.raises(KeyError):
        store.repository(tenant_b, repository.repository_id)
    with pytest.raises(KeyError):
        store.scope(tenant_a, "home")


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (_repository(provider_id="unknown-provider"), "provider_unsupported"),
        (_repository(criticality="urgent"), "validation_error"),
    ],
)
def test_repository_rejects_unrecognized_provider_or_criticality(
    data: dict[str, object], error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        CloudStore().add_repository(uuid4(), data, correlation_id="corr")


def test_scan_import_redacts_registered_secret_before_persistence() -> None:
    canary_value = "local-fixture-canary-value"
    redactor = Redactor(env={"ZOGO_CLOUD_TEST_TOKEN": canary_value})
    store = CloudStore(redactor=redactor)
    tenant_id = uuid4()
    repository = store.add_repository(tenant_id, _repository(), correlation_id="corr")

    imported = store.add_scan_import(
        tenant_id,
        repository.repository_id,
        "sarif",
        {
            "version": "2.1.0",
            "runs": [
                {"results": [{"message": {"text": f"reported value {canary_value}"}}]}
            ],
        },
        "issuer",
        "subject",
    )

    stored = store._import_payloads[imported.import_id]
    assert canary_value not in str(stored)
    assert "[REDACTED]" in str(stored)


def test_remediation_fails_closed_without_policy_and_verification() -> None:
    store = CloudStore()
    tenant_id = uuid4()
    finding = FindingRecord(
        finding_id=uuid4(),
        snapshot_id=uuid4(),
        finding_type="vulnerable_dependency",
        rule_id="DEP-01",
        severity="high",
        title="Fixture finding",
        locator_key="demo-package@1.0.0",
        evidence_ids=[uuid4()],
    )
    store._findings[(str(tenant_id), "cloud", finding.finding_id)] = finding
    remediation = store.create_remediation(
        tenant_id,
        finding.finding_id,
        "issue",
        "zogo-local",
        "requester",
    )

    with pytest.raises(ValueError, match="remediation_policy_misconfigured"):
        store.approve_remediation(
            tenant_id,
            remediation.remediation_id,
            "zogo-local",
            "approver",
        )

    unchanged = store.remediation(tenant_id, remediation.remediation_id)
    assert unchanged.status == "pending_approval"
    assert unchanged.provider_reference is None
    assert store.finding(tenant_id, finding.finding_id).status == "open"
    with pytest.raises(KeyError):
        store.approve_remediation(uuid4(), remediation.remediation_id, "issuer", "subject")


def test_remediation_route_returns_503_without_policy_and_verification() -> None:
    store = CloudStore()
    tenant_id = uuid4()
    finding = FindingRecord(
        finding_id=uuid4(),
        snapshot_id=uuid4(),
        finding_type="vulnerable_dependency",
        rule_id="DEP-01",
        severity="high",
        title="Fixture finding",
        locator_key="demo-package@1.0.0",
        evidence_ids=[uuid4()],
    )
    store._findings[(str(tenant_id), "cloud", finding.finding_id)] = finding
    remediation = store.create_remediation(
        tenant_id,
        finding.finding_id,
        "issue",
        "zogo-local",
        "requester",
    )
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(module_stores={"cloud": {"cloud_routes": store}})
        )
    )
    context = RequestContext(
        subject="admin",
        issuer="zogo-local",
        tenant_id=tenant_id,
        tenant_name="Test Tenant",
        app_id="cloud",
        role=Role.ADMIN,
        correlation_id="corr-test",
    )
    endpoint = next(
        route.endpoint
        for route in build_router().routes
        if isinstance(route, APIRoute)
        and route.path == "/cloud/remediations/{remediation_id}/decision"
    )

    with pytest.raises(ApiError) as error:
        asyncio.run(
            endpoint(
                remediation.remediation_id,
                ApprovalRequest(decision="approve", rationale="approved"),
                request,
                context,
                "cloud",
            )
        )

    assert error.value.code == "remediation_policy_misconfigured"
    assert error.value.status_code == 503
    assert store.remediation(tenant_id, remediation.remediation_id).status == "pending_approval"
    assert store.finding(tenant_id, finding.finding_id).status == "open"
