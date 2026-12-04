"""Create bounded Strands tool declarations from the effective allowlist."""

from __future__ import annotations

from ..tools.broker import ToolBroker


class ToolBridge:
    def __init__(self, broker: ToolBroker) -> None:
        self.broker = broker

    def declarations(self) -> list[dict[str, object]]:
        return self.broker.exposed_declarations()
