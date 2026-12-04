"""Deterministic scan import validation and storage metadata."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import ValidationError

from .models import NpmAuditModel, PipAuditModel, SarifModel

ScanFormat = Literal["sarif", "pip_audit", "npm_audit"]


@dataclass(frozen=True)
class ScanImportDraft:
    format: ScanFormat
    tool_name: str
    tool_version: str
    result_count: int
    checksum: str
    payload: dict[str, object]


def validate_scan(
    format_name: str,
    payload: object,
    max_bytes: int = 26_214_400,
    max_results: int = 10_000,
) -> ScanImportDraft:
    if format_name not in {"sarif", "pip_audit", "npm_audit"}:
        raise ValueError("scan_format_unsupported")
    if not isinstance(payload, dict):
        raise ValueError("scan_import_invalid")
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    if len(raw) > max_bytes:
        raise ValueError("scan_import_invalid")
    try:
        if format_name == "sarif":
            model = SarifModel.model_validate(payload)
            count = sum(len(run.get("results", [])) for run in model.runs if isinstance(run, dict))
            tool_name, tool_version = "SARIF", model.version
        elif format_name == "pip_audit":
            model = PipAuditModel.model_validate(payload)
            count = sum(len(dep.vulns) for dep in model.dependencies)
            tool_name, tool_version = "pip-audit", "imported"
        else:
            model = NpmAuditModel.model_validate(payload)
            count = len(model.vulnerabilities)
            tool_name, tool_version = "npm audit", "2"
    except ValidationError:
        raise ValueError("scan_import_invalid") from None
    if count > max_results:
        raise ValueError("scan_import_invalid")
    return ScanImportDraft(
        format_name,
        tool_name,
        tool_version,
        count,
        hashlib.sha256(raw).hexdigest(),
        payload,
    )
