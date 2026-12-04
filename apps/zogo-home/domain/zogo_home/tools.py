"""Static ZOGO Home tool declarations (Requirements 1.8, 1.9, 15.13, RD-4).

The single source of truth is ``tool_catalog.json`` next to this module. The boundary
checks H6 and H8 of ``scripts/validate_workspace.py`` validate the same file, and the
Tool registrations of tasks 12.3, 13.4, 14.2 and 14.3 are built from these
declarations, so the checked set and the registered set cannot drift apart.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

TOOL_CATALOG_PATH: Final = Path(__file__).resolve().parent / "tool_catalog.json"

HOME_VALVE_CLOSE_TOOL: Final = "home_valve_close"
HOME_READBACK_TOOL: Final = "home_readback_collect"


@dataclass(frozen=True)
class ToolDeclaration:
    """One declared Home Tool: the metadata the boundary checks H6 and H8 assert."""

    name: str
    sensitivity: str
    idempotent_safe: bool
    approval_mandatory: bool
    db_writing: bool
    db_writing_schema: str | None


def _load_catalog() -> tuple[ToolDeclaration, ...]:
    data = json.loads(TOOL_CATALOG_PATH.read_text(encoding="utf-8"))
    tools = data["tools"]
    return tuple(
        ToolDeclaration(
            name=item["name"],
            sensitivity=item["sensitivity"],
            idempotent_safe=item["idempotent_safe"],
            approval_mandatory=item["approval_mandatory"],
            db_writing=item["db_writing"],
            db_writing_schema=item["db_writing_schema"],
        )
        for item in tools
    )


HOME_TOOL_DECLARATIONS: Final[tuple[ToolDeclaration, ...]] = _load_catalog()
HOME_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    declaration.name for declaration in HOME_TOOL_DECLARATIONS
)
HOME_READ_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    declaration.name for declaration in HOME_TOOL_DECLARATIONS if declaration.sensitivity == "read"
)
