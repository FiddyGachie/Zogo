"""Explicit mission tool registry (R10, R25, R27)."""

from __future__ import annotations

import re

from agent_runtime.tools.invoker_ports import ToolAdapter
from mission_core.domain.models import Sensitivity, ToolRegistration, ToolRegistrationError

NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
SCHEMA_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
PROHIBITED_PERMISSIONS = frozenset({"shell", "filesystem", "network_unrestricted"})
RESERVED_SCHEMAS = frozenset({"platform", "information_schema"})


def validate_db_writing_schema(schema_name: str) -> None:
    if (
        not SCHEMA_NAME_PATTERN.fullmatch(schema_name)
        or schema_name in RESERVED_SCHEMAS
        or schema_name.startswith("pg_")
    ):
        raise ToolRegistrationError("invalid db_writing schema name")


class ToolRegistry:
    """Resolves tools only through an explicit in-code mapping filled by ``register``."""

    def __init__(self) -> None:
        self._tools: dict[tuple[str, str], tuple[ToolRegistration, ToolAdapter]] = {}

    def register(self, registration: ToolRegistration, adapter: ToolAdapter) -> None:
        if not isinstance(registration, ToolRegistration):
            raise ToolRegistrationError("registration must be a ToolRegistration")
        if not NAME_PATTERN.fullmatch(registration.name):
            raise ToolRegistrationError("invalid tool name")
        if not callable(getattr(adapter, "describe_target", None)):
            raise ToolRegistrationError("adapter without describe_target")
        if not registration.permissions:
            raise ToolRegistrationError("permissions must not be empty")
        if registration.permissions & PROHIBITED_PERMISSIONS:
            raise ToolRegistrationError("prohibited permission")
        if registration.sensitivity is Sensitivity.READ and not registration.idempotent_safe:
            raise ToolRegistrationError("read tool must be idempotent_safe")
        if registration.db_writing_schema is not None:
            if not registration.db_writing:
                raise ToolRegistrationError("db_writing_schema requires db_writing")
            validate_db_writing_schema(registration.db_writing_schema)
        key = (registration.name, registration.version)
        if key in self._tools:
            raise ToolRegistrationError("duplicate tool registration")
        self._tools[key] = (registration, adapter)

    def resolve(self, name: str, version: str) -> ToolRegistration | None:
        entry = self._tools.get((name, version))
        return entry[0] if entry else None

    def resolve_adapter(self, name: str, version: str) -> ToolAdapter | None:
        entry = self._tools.get((name, version))
        return entry[1] if entry else None

    def registrations(self) -> tuple[ToolRegistration, ...]:
        """All registered tools in a stable order (name, version)."""
        return tuple(self._tools[key][0] for key in sorted(self._tools))

    def is_registered(self, name: str, version: str) -> bool:
        return (name, version) in self._tools

    @staticmethod
    def is_write_capable(registration: ToolRegistration) -> bool:
        return registration.sensitivity is not Sensitivity.READ
