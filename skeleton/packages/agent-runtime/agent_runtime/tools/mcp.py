"""MCP tool catalog and review-only adapter."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .invoker_ports import DefinitiveAdapterError, ToolContext, ToolOutcome, ToolResult


@dataclass(frozen=True)
class McpReviewRecord:
    server_id: str
    tool_name: str
    permissions: frozenset[str]
    schema_sha256: str
    reviewed_by: str
    reviewed_at: str


class McpCatalog:
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def load(self) -> list[dict[str, object]]:
        if os.getenv("ZOGO_MCP_ENABLED", "false").lower() != "true":
            return []
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("servers"), list):
            raise ValueError("mcp_server_not_configured")
        return [item for item in data["servers"] if isinstance(item, dict)]


class McpToolAdapter:
    def __init__(self, review: McpReviewRecord, client: object) -> None:
        self.review = review
        self.client = client

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        return self.review.tool_name, "execute"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        send = getattr(self.client, "send", None)
        if send is None:
            raise DefinitiveAdapterError("MCP client unavailable")
        try:
            value = await send(self.review.tool_name, payload)
        except Exception as error:
            raise DefinitiveAdapterError(str(error)) from error
        return ToolResult(
            outcome=ToolOutcome.COMPLETED,
            provider_call_made=True,
            output=value if isinstance(value, dict) else {"value": value},
        )
