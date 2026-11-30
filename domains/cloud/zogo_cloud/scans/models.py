"""Strict first-scope scan import models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScanModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class SarifModel(ScanModel):
    version: Literal["2.1.0"]
    runs: list[dict[str, object]] = Field(max_length=100)


class PipVulnerability(ScanModel):
    id: str
    fix_versions: list[str] = Field(default_factory=list)


class PipDependency(ScanModel):
    name: str
    version: str
    vulns: list[PipVulnerability] = Field(default_factory=list)


class PipAuditModel(ScanModel):
    dependencies: list[PipDependency] = Field(default_factory=list)


class NpmVulnerability(ScanModel):
    name: str | None = None
    severity: str
    range: str | None = None
    via: list[object] = Field(default_factory=list)


class NpmAuditModel(ScanModel):
    auditReportVersion: Literal[2]
    vulnerabilities: dict[str, NpmVulnerability]
