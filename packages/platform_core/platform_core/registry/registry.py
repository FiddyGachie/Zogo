"""App_Registry and App_Definition (Requirement 8).

Registration API for task 10.2 and the loader:

* ``AppRegistry.register(raw, modules=...)`` validates one raw manifest against the given module
  allowlist and stores it (used by the registration endpoint and ``load_directory``).
* ``AppRegistry.register_definition(definition)`` validates an ``AppDefinition`` from an entry
  point or the Composition_Root and stores manifest, allowlist and env template together.
* ``get`` / ``get_definition`` / ``app_ids`` / ``manifests`` read the registry. Installation per
  tenant is a separate concern (``platform.app_installation``).
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from platform_core.registry.manifest import AppManifest, ManifestError, validate_manifest

MANIFEST_SUFFIXES = frozenset({".yaml", ".yml", ".json"})
MAX_MANIFEST_BYTES = 256 * 1024


@dataclass(frozen=True)
class AppDefinition:
    """What an app supplies: its raw manifest, its own Module_Allowlist and its env template."""

    manifest: Mapping[str, object]
    modules: Mapping[str, object]
    env_template: Path


@dataclass(frozen=True)
class ManifestFileFailure:
    """One manifest file that failed to load, with the error code and field paths."""

    path: Path
    code: str
    details: tuple[str, ...]


class ManifestLoadError(Exception):
    """``load_directory`` found at least one invalid manifest file."""

    def __init__(self, failures: list[ManifestFileFailure]) -> None:
        super().__init__(f"{len(failures)} manifest file(s) failed validation")
        self.failures: list[ManifestFileFailure] = failures


def read_manifest_file(path: Path) -> object:
    """Parse one YAML or JSON manifest file (safe loader, size capped).

    Raises ``ManifestError("invalid_manifest", ...)`` when the file is unreadable or unparseable.
    The error never echoes file content.
    """
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise ManifestError("invalid_manifest", ["<file too large>"])
        text = path.read_text(encoding="utf-8")
        return yaml.safe_load(text)  # JSON is a YAML subset
    except ManifestError:
        raise
    except (OSError, UnicodeDecodeError):
        raise ManifestError("invalid_manifest", ["<file unreadable>"]) from None
    except yaml.YAMLError:
        raise ManifestError("invalid_manifest", ["<file is not valid YAML or JSON>"]) from None


MANIFEST_FILE_NAME = "manifest.yaml"
ENV_TEMPLATE_FILE_NAME = "env.example"


def _locate(package_dir: Path, name: str) -> Path:
    """Find a data file next to the package (wheel install) or one level up (source checkout)."""
    for candidate in (package_dir / name, package_dir.parent / name):
        if candidate.is_file():
            return candidate
    raise ManifestError("invalid_manifest", [f"<{name} not found>"])


def definition_from_package(package_dir: Path, modules: Mapping[str, object]) -> AppDefinition:
    """Build an ``AppDefinition`` from ``manifest.yaml`` and ``env.example`` shipped by an app.

    ``package_dir`` is the app's Python package directory. A wheel carries both files inside it;
    an editable or source checkout keeps them beside the package. Raises ``ManifestError`` when a
    file is missing, unreadable or not a mapping. Full validation happens at registration.
    """
    manifest = read_manifest_file(_locate(package_dir, MANIFEST_FILE_NAME))
    if not isinstance(manifest, Mapping):
        raise ManifestError("invalid_manifest", ["<root>"])
    return AppDefinition(
        manifest=manifest,
        modules=modules,
        env_template=_locate(package_dir, ENV_TEMPLATE_FILE_NAME),
    )


class AppRegistry:
    """In-process registry of validated manifests keyed by ``app_id``. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._manifests: dict[str, AppManifest] = {}
        self._definitions: dict[str, AppDefinition] = {}

    def register(self, raw: Mapping[str, object], *, modules: Mapping[str, object]) -> AppManifest:
        """Validate ``raw`` and store it. Raises ``ManifestError`` and registers nothing on failure.

        ``modules`` is the Module_Allowlist of the app's own definition (Requirement 8.6).
        """
        manifest = validate_manifest(raw)
        unknown = sorted({name for name in manifest.modules if name not in modules})
        if unknown:
            raise ManifestError("unknown_module", unknown)
        with self._lock:
            if manifest.app_id in self._manifests:
                raise ManifestError("duplicate_app_id", [manifest.app_id])
            self._manifests[manifest.app_id] = manifest
        return manifest

    def register_definition(self, definition: AppDefinition) -> AppManifest:
        """Validate and store an ``AppDefinition`` (entry point or Composition_Root)."""
        if not isinstance(definition.env_template, Path) or not definition.env_template.is_file():
            raise ManifestError("invalid_manifest", ["env_template"])
        manifest = self.register(definition.manifest, modules=definition.modules)
        with self._lock:
            self._definitions[manifest.app_id] = definition
        return manifest

    def get(self, app_id: str) -> AppManifest | None:
        """Return the manifest registered under ``app_id``, or ``None``."""
        with self._lock:
            return self._manifests.get(app_id)

    def get_definition(self, app_id: str) -> AppDefinition | None:
        """Return the definition registered through ``register_definition``, or ``None``."""
        with self._lock:
            return self._definitions.get(app_id)

    def app_ids(self) -> list[str]:
        """Registered ``app_id`` values, sorted."""
        with self._lock:
            return sorted(self._manifests)

    def manifests(self) -> list[AppManifest]:
        """Registered manifests, sorted by ``app_id``."""
        with self._lock:
            return [self._manifests[app_id] for app_id in sorted(self._manifests)]

    def load_directory(self, path: Path, *, modules: Mapping[str, object]) -> list[AppManifest]:
        """Register every manifest file (``.yaml``, ``.yml``, ``.json``) directly under ``path``.

        Files are read in name order and all are attempted. If any fails, raises
        ``ManifestLoadError`` listing each failing file path and its error code and field paths,
        so startup can log them and exit non-zero (Requirement 8.12).
        """
        loaded: list[AppManifest] = []
        failures: list[ManifestFileFailure] = []
        files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix in MANIFEST_SUFFIXES)
        for file in files:
            try:
                raw = read_manifest_file(file)
                if not isinstance(raw, Mapping):
                    raise ManifestError("invalid_manifest", ["<root>"])
                loaded.append(self.register(raw, modules=modules))
            except ManifestError as exc:
                failures.append(ManifestFileFailure(file, exc.code, tuple(exc.details)))
        if failures:
            raise ManifestLoadError(failures)
        return loaded
