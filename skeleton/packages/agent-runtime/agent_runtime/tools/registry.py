"""Explicit narrow tool registration rules."""

from __future__ import annotations

import re

NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
PERMISSION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
PROHIBITED_PERMISSIONS = frozenset({"shell", "filesystem", "network_unrestricted", "cloud_admin"})
PROHIBITED_NAMES = frozenset(
    {"shell", "python_repl", "file_read", "file_write", "editor", "http_request", "use_aws"}
)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[tuple[str, str], tuple[object, object]] = {}
        self.disabled: set[tuple[str, str]] = set()

    def register(self, registration: object, adapter: object) -> None:
        name = getattr(registration, "name", None)
        version = getattr(registration, "version", None)
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
            raise ValueError("invalid tool name")
        if name in PROHIBITED_NAMES:
            raise ValueError("tool_name_prohibited")
        if not isinstance(version, str) or not version:
            raise ValueError("invalid_tool_registration")
        permissions = getattr(registration, "permissions", frozenset())
        if not permissions:
            raise ValueError("invalid_tool_registration")
        for permission in permissions:
            if permission in PROHIBITED_PERMISSIONS:
                raise ValueError("tool_permission_prohibited")
            if not PERMISSION_PATTERN.fullmatch(permission):
                raise ValueError("invalid_tool_registration")
        input_schema = getattr(registration, "input_schema", {})
        if (
            not isinstance(input_schema, dict)
            or input_schema.get("additionalProperties") is not False
        ):
            raise ValueError("tool_schema_invalid")
        for forbidden in ("tenant_id", "app_id", "mission_id"):
            if forbidden in input_schema.get("properties", {}):
                raise ValueError("tool_schema_scope_field")
        output_schema = getattr(registration, "output_schema", {})
        if not isinstance(output_schema, dict) or output_schema.get("type") != "object":
            raise ValueError("tool_schema_invalid")
        sensitivity = str(getattr(registration, "sensitivity", ""))
        if "read" in sensitivity and not getattr(registration, "idempotent_safe", False):
            raise ValueError("invalid_tool_registration")
        key = (name, version)
        if key in self._tools:
            raise ValueError("duplicate_tool")
        self._tools[key] = (registration, adapter)

    def resolve(self, name: str, version: str) -> tuple[object, object] | None:
        return self._tools.get((name, version))

    def get_registration(self, name: str, version: str) -> object | None:
        pair = self._tools.get((name, version))
        return pair[0] if pair else None

    def is_disabled(self, name: str, version: str) -> bool:
        return (name, version) in self.disabled
