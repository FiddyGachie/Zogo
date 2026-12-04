"""Untrusted content input."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class UntrustedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    block_id: str
    kind: Literal[
        "document",
        "repository",
        "log",
        "ticket",
        "tool_output",
        "mcp_description",
        "other",
    ]
    source: str
    locator: str
    evidence_id: UUID | None = None
    content: str
