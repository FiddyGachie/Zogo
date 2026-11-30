"""Cloud tool registrations preserve approval and lease-fencing boundaries."""

from __future__ import annotations

import re

from mission_core.domain.models import Sensitivity
from zogo_cloud.manifest import cloud_tool_registrations

_DB_WRITING_TOOLS = {
    "cloud_ingest_repository",
    "cloud_scan_import_normalise",
    "cloud_analyse_normalise",
    "cloud_graph_build",
    "cloud_risk_score",
    "cloud_forecast_build",
}
_WRITE_TOOLS = {"cloud_issue_create", "cloud_patch_propose"}
_AGENT_TOOLS = {
    "cloud_findings_list",
    "cloud_graph_get_paths",
    "cloud_evidence_get_excerpt",
    "cloud_repo_read_file",
}


def test_cloud_registrations_fence_database_writes_and_gate_provider_writes() -> None:
    registrations = {item.name: item for item in cloud_tool_registrations()}

    assert _DB_WRITING_TOOLS <= registrations.keys()
    assert _WRITE_TOOLS <= registrations.keys()
    for name, registration in registrations.items():
        assert registration.db_writing is (name in _DB_WRITING_TOOLS)
        assert registration.approval_mandatory is (name in _WRITE_TOOLS)
        if name in _DB_WRITING_TOOLS:
            assert registration.sensitivity is Sensitivity.READ
            assert registration.idempotent_safe
        if name in _WRITE_TOOLS:
            assert registration.sensitivity is Sensitivity.WRITE
            assert not registration.idempotent_safe
        if name in _AGENT_TOOLS:
            assert not registration.db_writing
            assert not registration.approval_mandatory
        assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)
        assert all(
            re.fullmatch(r"[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)+", permission)
            for permission in registration.permissions
        )
