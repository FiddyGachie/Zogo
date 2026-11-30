"""Server-side catalog of Mission_Types (R2.11 to R2.13).

Each spec holds the inputs schema, the required capabilities and the initial tasks.

The catalog is the only source the API consults to decide whether a ``mission_type`` is registered
for an app. Nothing here comes from the client. Schemas are checked when the catalog is built, so a
malformed schema stops startup instead of failing a request.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from mission_core.services.create_ports import NewTask

MAX_SCHEMA_DETAILS = 50


@dataclass(frozen=True)
class MissionTypeSpec:
    app_id: str
    mission_type: str
    inputs_schema: Mapping[str, Any] = field(default_factory=lambda: {"type": "object"})
    required_capabilities: tuple[str, ...] = ()
    tasks: tuple[NewTask, ...] = ()


class MissionCatalog(Protocol):
    def get(self, app_id: str, mission_type: str) -> MissionTypeSpec | None: ...


class StaticMissionCatalog:
    """Immutable ``(app_id, mission_type) -> spec`` map filled at startup."""

    def __init__(self, specs: Iterable[MissionTypeSpec] = ()) -> None:
        self._specs: dict[tuple[str, str], MissionTypeSpec] = {}
        for spec in specs:
            Draft202012Validator.check_schema(dict(spec.inputs_schema))
            self._specs[(spec.app_id, spec.mission_type)] = spec

    def get(self, app_id: str, mission_type: str) -> MissionTypeSpec | None:
        return self._specs.get((app_id, mission_type))


def _safe_path(schema: object, path: Sequence[str | int]) -> list[str | int]:
    """Error location without client-chosen keys: undeclared property names become ``*``."""
    safe: list[str | int] = []
    node: object = schema
    for part in path:
        if isinstance(part, int):
            safe.append(part)
            items = node.get("items") if isinstance(node, dict) else None
            node = items if isinstance(items, dict) else None
            continue
        properties = node.get("properties") if isinstance(node, dict) else None
        if isinstance(properties, dict) and part in properties:
            safe.append(part)
            node = properties[part]
        else:
            safe.append("*")
            node = None
    return safe


def inputs_violations(schema: Mapping[str, Any], inputs: object) -> list[dict[str, Any]]:
    """One detail per schema violation: location and keyword, never the submitted value (R2.12)."""
    validator = Draft202012Validator(dict(schema))
    details: list[dict[str, Any]] = []
    for error in validator.iter_errors(inputs):
        loc: list[str | int] = ["body", "inputs", *_safe_path(schema, list(error.absolute_path))]
        details.append({"loc": loc, "msg": f"Does not satisfy '{error.validator}'"})
    details.sort(key=lambda item: ([str(part) for part in item["loc"]], item["msg"]))
    return details[:MAX_SCHEMA_DETAILS]
