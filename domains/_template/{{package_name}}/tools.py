"""Tool registrations and adapters for {{app_title}}.

A tool is enabled only when it has both a ``ToolRegistration`` (the declaration) and a
``ToolAdapter`` (the code). ``ToolRegistry.register(registration, adapter)`` takes both.

Sensitivity pattern:

* ``Sensitivity.READ``: ``idempotent_safe=True``, ``approval_mandatory=False``. The caller needs
  every permission in ``permissions``.
* ``Sensitivity.WRITE`` and above: ``idempotent_safe=False``, ``approval_mandatory=True``. Needs
  a matching ``PolicyRule`` (see ``policies``), a human approval bound to the action hash, an
  idempotency key, an action receipt and a verifier. Deny by default: do not add an entry to
  ``build_tool_entries`` until all of that exists.

Tool inputs never carry a tenant. The adapter reads the tenant from ``ToolContext``, which the
platform fills from the mission record.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from agent_runtime.tools.invoker_ports import (
    ToolAdapter,
    ToolContext,
    ToolOutcome,
    ToolResult,
)
from mission_core.domain.models import Sensitivity, ToolRegistration

from .services import {{AppTitle}}Service, default_service

ITEMS_LIST_TOOL = "{{app_id}}_items_list"
ITEMS_READ_PERMISSION = "{{app_id}}.items.read"
ITEMS_WRITE_PERMISSION = "{{app_id}}.items.write"
TOOL_VERSION = "1"


def items_list_registration() -> ToolRegistration:
    """READ tool: list the calling tenant's items."""
    return ToolRegistration(
        name=ITEMS_LIST_TOOL,
        version=TOOL_VERSION,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {"type": "object", "additionalProperties": True},
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
        permissions=frozenset({ITEMS_READ_PERMISSION}),
        sensitivity=Sensitivity.READ,
        idempotent_safe=True,
        description="List {{app_title}} items of the calling tenant (read-only).",
        timeout_seconds=30,
    )


def example_write_registration() -> ToolRegistration:
    """Pattern for a WRITE tool. NOT registered: it has no adapter, so it stays disabled.

    Copy it, add an adapter and a ``PolicyRule``, then add the pair to ``build_tool_entries``.
    """
    return ToolRegistration(
        name="{{app_id}}_item_create",
        version=TOOL_VERSION,
        input_schema={
            "type": "object",
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["name"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "additionalProperties": True},
        permissions=frozenset({ITEMS_WRITE_PERMISSION}),
        sensitivity=Sensitivity.WRITE,
        idempotent_safe=False,
        description="Create one {{app_title}} item (write: requires approval).",
        approval_mandatory=True,
        timeout_seconds=30,
    )


class ItemsListAdapter:
    """Adapter for ``{{app_id}}_items_list``. Satisfies ``ToolAdapter``."""

    name = ITEMS_LIST_TOOL
    version = TOOL_VERSION
    permissions = frozenset({ITEMS_READ_PERMISSION})

    def __init__(self, service_factory: Callable[[], {{AppTitle}}Service] = default_service) -> None:
        self._service_factory = service_factory

    def describe_target(self, arguments: dict[str, object]) -> tuple[str, str]:
        """``(resource, operation)`` used for policy evaluation and the audit trail."""
        return "{{app_id}}:items", "list"

    async def execute(self, context: ToolContext, payload: dict[str, object]) -> ToolResult:
        tenant_id = UUID(context.tenant_id)
        items = self._service_factory().list_items(tenant_id)
        return ToolResult(
            outcome=ToolOutcome.COMPLETED,
            provider_call_made=False,
            output={"items": [item.model_dump(mode="json") for item in items]},
        )


@dataclass(frozen=True)
class ToolEntry:
    """One registration with its adapter: the only unit ``ToolRegistry`` accepts."""

    registration: ToolRegistration
    adapter: ToolAdapter


def build_tool_registrations() -> list[ToolRegistration]:
    """Declarations only. Useful for schema checks and documentation."""
    return [items_list_registration()]


def build_tool_entries(
    service_factory: Callable[[], {{AppTitle}}Service] = default_service,
) -> list[ToolEntry]:
    """Every enabled tool with its adapter, in registration order."""
    return [ToolEntry(items_list_registration(), ItemsListAdapter(service_factory))]
