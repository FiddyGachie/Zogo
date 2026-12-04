"""The ``cloud`` Module_Allowlist and App_Definition (Requirement 8.10)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from mission_core.domain.models import Sensitivity, ToolRegistration
from platform_core.registry import AppDefinition, definition_from_package

from .routes import CLOUD_ROUTES


@dataclass(frozen=True)
class ModuleStub:
    """Registered Cloud module implementation."""

    name: str


CLOUD_MODULES: Final[Mapping[str, object]] = {
    name: CLOUD_ROUTES if name == "cloud_routes" else ModuleStub(name)
    for name in (
        "cloud_routes",
        "cloud_tools",
        "cloud_mission_types",
        "cloud_agents",
        "cloud_verifiers",
        "cloud_policies",
    )
}


def get_app_definition() -> AppDefinition:
    """Manifest, Module_Allowlist and env template of the cloud app."""
    return definition_from_package(Path(__file__).resolve().parent, CLOUD_MODULES)


def cloud_tool_registrations() -> tuple[ToolRegistration, ...]:
    read_schema = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }
    db_writing_tools = frozenset(
        {
            "cloud_ingest_repository",
            "cloud_scan_import_normalise",
            "cloud_analyse_normalise",
            "cloud_graph_build",
            "cloud_risk_score",
            "cloud_forecast_build",
        }
    )
    base = dict(
        version="1",
        input_schema=read_schema,
        output_schema={"type": "object", "additionalProperties": True},
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="ZOGO Cloud read operation",
    )
    registrations: list[ToolRegistration] = []
    for name, permission in (
        ("cloud_repo_get_metadata", "cloud.repo.read"),
        ("cloud_repo_list_tree", "cloud.repo.read"),
        ("cloud_repo_read_file", "cloud.repo.read"),
        ("cloud_ingest_repository", "cloud.repo.read"),
        ("cloud_scan_import_normalise", "cloud.scan.read"),
        ("cloud_analyse_normalise", "cloud.repo.read"),
        ("cloud_graph_build", "cloud.graph.read"),
        ("cloud_graph_get_paths", "cloud.graph.read"),
        ("cloud_risk_score", "cloud.analysis.run"),
        ("cloud_forecast_build", "cloud.analysis.run"),
        ("cloud_findings_list", "cloud.findings.read"),
        ("cloud_evidence_get_excerpt", "cloud.evidence.read"),
        ("cloud_remediation_prepare_issue", "cloud.remediation.prepare"),
        ("cloud_remediation_prepare_patch", "cloud.remediation.prepare"),
        ("cloud_issue_find_by_marker", "cloud.issue.read"),
    ):
        registrations.append(
            ToolRegistration(
                name=name,
                permissions=frozenset({permission}),
                db_writing=name in db_writing_tools,
                **base,
            )
        )
    registrations.append(
        ToolRegistration(
            name="cloud_issue_create",
            version="1",
            input_schema=read_schema,
            output_schema={"type": "object", "additionalProperties": True},
            permissions=frozenset({"cloud.issue.write"}),
            sensitivity=Sensitivity.WRITE,
            idempotent_safe=False,
            description="Create one marked GitHub issue",
            approval_mandatory=True,
            db_writing=False,
        )
    )
    registrations.append(
        ToolRegistration(
            name="cloud_patch_propose",
            version="1",
            input_schema=read_schema,
            output_schema={"type": "object", "additionalProperties": True},
            permissions=frozenset({"cloud.patch.write"}),
            sensitivity=Sensitivity.WRITE,
            idempotent_safe=False,
            description="Store one patch proposal",
            approval_mandatory=True,
            db_writing=False,
        )
    )
    return tuple(registrations)


def register_cloud(*registries: object) -> tuple[ToolRegistration, ...]:
    registrations = cloud_tool_registrations()
    for registry in registries:
        register = getattr(registry, "register", None)
        if callable(register):
            for registration in registrations:
                register(registration)
    return registrations
