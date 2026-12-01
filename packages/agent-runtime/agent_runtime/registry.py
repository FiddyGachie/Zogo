"""Explicit in-process agent definition registry."""

from __future__ import annotations

from .schemas.definition import AgentDefinition


class AgentRegistry:
    def __init__(self) -> None:
        self._definitions: dict[tuple[str, str], AgentDefinition] = {}
        self._frozen = False

    def register(self, definition: AgentDefinition) -> None:
        if self._frozen:
            raise ValueError("agent registry is frozen")
        serialized = definition.model_dump(mode="json")
        forbidden = {"secret", "password", "token", "api_key"}

        def contains_secret(value: object) -> bool:
            if isinstance(value, dict):
                return any(
                    str(key).lower() in forbidden or contains_secret(item)
                    for key, item in value.items()
                )
            if isinstance(value, list):
                return any(contains_secret(item) for item in value)
            return False

        if contains_secret(serialized):
            raise ValueError("invalid_agent_definition")
        key = (definition.agent_id, definition.version)
        if key in self._definitions:
            raise ValueError("duplicate agent definition")
        self._definitions[key] = definition

    def get(self, agent_id: str, version: str) -> AgentDefinition | None:
        return self._definitions.get((agent_id, version))

    def freeze(self) -> None:
        self._frozen = True

    def validate_against_mission_type(
        self,
        definition: AgentDefinition,
        mission_tool_allowlist: frozenset[tuple[str, str]],
    ) -> AgentDefinition:
        effective = frozenset(
            (ref.name, ref.version)
            for ref in definition.tool_allowlist
            if (ref.name, ref.version) in mission_tool_allowlist
        )
        if len(effective) != len(definition.tool_allowlist):
            return definition.model_copy(
                update={
                    "tool_allowlist": [
                        ref
                        for ref in definition.tool_allowlist
                        if (ref.name, ref.version) in effective
                    ]
                }
            )
        return definition

    def populate_registry(self, definitions: list[AgentDefinition]) -> None:
        for definition in sorted(definitions, key=lambda item: (item.agent_id, item.version)):
            self.register(definition)
