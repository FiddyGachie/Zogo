"""App manifest schema, registry and entry-point loader (Requirement 8)."""

from __future__ import annotations

from platform_core.registry.bootstrap import exit_on_load_failures, load_registry
from platform_core.registry.loader import (
    ALLOWED_ENTRY_POINT_GROUPS,
    AppLoadResult,
    LoadFailure,
    load_apps,
)
from platform_core.registry.manifest import (
    FORBIDDEN_KEYS,
    SUPPORTED_MANIFEST_VERSIONS,
    AppManifest,
    ManifestError,
    ManifestErrorCode,
    find_forbidden_keys,
    manifest_from_json,
    manifest_to_json,
    validate_manifest,
)
from platform_core.registry.registry import (
    AppDefinition,
    AppRegistry,
    ManifestFileFailure,
    ManifestLoadError,
    definition_from_package,
    read_manifest_file,
)

__all__ = [
    "ALLOWED_ENTRY_POINT_GROUPS",
    "FORBIDDEN_KEYS",
    "SUPPORTED_MANIFEST_VERSIONS",
    "AppDefinition",
    "AppLoadResult",
    "AppManifest",
    "AppRegistry",
    "LoadFailure",
    "ManifestError",
    "ManifestErrorCode",
    "ManifestFileFailure",
    "ManifestLoadError",
    "definition_from_package",
    "exit_on_load_failures",
    "find_forbidden_keys",
    "load_apps",
    "load_registry",
    "manifest_from_json",
    "manifest_to_json",
    "read_manifest_file",
    "validate_manifest",
]
