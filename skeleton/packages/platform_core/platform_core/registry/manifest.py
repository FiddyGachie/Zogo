"""App_Manifest schema, version set, forbidden-key walk and ``ManifestError`` (Requirement 8).

Pure logic: nothing here touches the filesystem, the database or the import system.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictInt,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
)

SUPPORTED_MANIFEST_VERSIONS: frozenset[int] = frozenset({1})
FORBIDDEN_KEYS: frozenset[str] = frozenset({"secret", "password", "token", "api_key"})

APP_ID_REGEX = r"^[a-z][a-z0-9_]{2,31}$"
TOOL_NAME_REGEX = r"^[a-zA-Z0-9_-]{1,64}$"

ManifestErrorCode = Literal[
    "invalid_manifest",
    "unsupported_manifest_version",
    "unknown_module",
    "duplicate_app_id",
]

AppId = Annotated[str, StringConstraints(pattern=APP_ID_REGEX)]
ToolName = Annotated[str, StringConstraints(pattern=TOOL_NAME_REGEX)]
ModuleName = Annotated[str, StringConstraints(min_length=1, max_length=128)]
PermissionName = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ManifestError(Exception):
    """A manifest was rejected. ``details`` holds field paths, supported versions or module names.

    Details never contain submitted values, only paths and names.
    """

    def __init__(self, code: ManifestErrorCode, details: list[str]) -> None:
        super().__init__(f"{code}: {', '.join(details)}")
        self.code: ManifestErrorCode = code
        self.details: list[str] = details


class AppManifest(BaseModel):
    """The validated, immutable description of one app (Requirement 8.1, 8.2, 8.22)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_version: StrictInt
    app_id: AppId
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(max_length=2000)]
    modules: tuple[ModuleName, ...]
    required_permissions: tuple[PermissionName, ...]
    storage_prefix: str
    tools: tuple[ToolName, ...] = ()

    @field_validator("storage_prefix")
    @classmethod
    def _prefix_matches_app_id(cls, value: str, info: ValidationInfo) -> str:
        app_id = info.data.get("app_id")
        if isinstance(app_id, str) and value != f"{app_id}/":
            raise ValueError("storage_prefix must equal app_id followed by '/'")
        return value


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def find_forbidden_keys(document: object, path: str = "") -> list[str]:
    """Return the path of every secret-like key at any nesting depth (Requirement 8.9).

    Matching is case-insensitive. Paths use ``a.b[0].key`` notation and never include values.
    """
    found: list[str] = []
    if isinstance(document, Mapping):
        for key, value in document.items():
            name = str(key)
            child = _join(path, name)
            if name.lower() in FORBIDDEN_KEYS:
                found.append(child)
            found.extend(find_forbidden_keys(value, child))
    elif isinstance(document, list | tuple):
        for index, item in enumerate(document):
            found.extend(find_forbidden_keys(item, f"{path}[{index}]"))
    return found


def _error_path(loc: tuple[int | str, ...]) -> str:
    path = ""
    for part in loc:
        path = f"{path}[{part}]" if isinstance(part, int) else _join(path, part)
    return path or "<root>"


def validation_paths(error: ValidationError) -> list[str]:
    """Field paths of every validation error, sorted and de-duplicated."""
    return sorted({_error_path(item["loc"]) for item in error.errors()})


def validate_manifest(raw: object) -> AppManifest:
    """Validate a raw manifest document. Raises ``ManifestError``; never returns a partial result.

    Order: shape and forbidden keys (``invalid_manifest``), then ``manifest_version``
    (``unsupported_manifest_version``), then the schema (``invalid_manifest``).
    """
    if not isinstance(raw, Mapping):
        raise ManifestError("invalid_manifest", ["<root>"])
    forbidden = find_forbidden_keys(raw)
    if forbidden:
        raise ManifestError("invalid_manifest", sorted(forbidden))
    version = raw.get("manifest_version")
    if isinstance(version, int) and not isinstance(version, bool):
        if version not in SUPPORTED_MANIFEST_VERSIONS:
            raise ManifestError(
                "unsupported_manifest_version",
                [str(v) for v in sorted(SUPPORTED_MANIFEST_VERSIONS)],
            )
    try:
        return AppManifest.model_validate(dict(raw))
    except ValidationError as exc:
        raise ManifestError("invalid_manifest", validation_paths(exc)) from None


def manifest_to_json(manifest: AppManifest) -> str:
    """Serialise a manifest to JSON (round-trip partner of ``validate_manifest``, Req. 8.11)."""
    return manifest.model_dump_json()


def manifest_from_json(text: str) -> AppManifest:
    """Parse JSON text through the schema, with the same error contract as ``validate_manifest``."""
    try:
        raw: object = json.loads(text)
    except ValueError:
        raise ManifestError("invalid_manifest", ["<root>"]) from None
    return validate_manifest(raw)
