"""Dependency manifest parsers for the Cloud MVP."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from typing import Literal

from .versions import semver_parse


@dataclass(frozen=True)
class Package:
    ecosystem: Literal["pypi", "npm"]
    name: str
    version: str
    manifest_path: str
    scope: Literal["runtime", "development", "unknown"]
    resolved: bool
    # False when the lockfile says the package does not come from the public registry.
    registry_source: bool = True


_PUBLIC_PYPI_INDEX = "https://pypi.org/simple"


def _uv_source_is_public_registry(source: object) -> bool:
    if source is None:
        return True
    if not isinstance(source, dict):
        return False
    registry = source.get("registry")
    return (
        len(source) == 1
        and isinstance(registry, str)
        and registry.rstrip("/") == _PUBLIC_PYPI_INDEX
    )


@dataclass(frozen=True)
class ParseResult:
    packages: tuple[Package, ...]
    observations: tuple[dict[str, object], ...]


def normalise_pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirements(text: str, path: str) -> ParseResult:
    if len(text.splitlines()) > 100000:
        return ParseResult((), ({"observation_type": "manifest_size_rejected", "path": path},))
    packages: list[Package] = []
    observations: list[dict[str, object]] = []
    pin = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?==([^;\s]+)")
    for line_number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r", "-c")):
            reason = "include"
        elif line.startswith(("-e", "--editable")):
            reason = "editable"
        elif "://" in line:
            reason = "url"
        else:
            match = pin.match(line)
            if match:
                packages.append(
                    Package(
                        "pypi",
                        normalise_pypi_name(match.group(1)),
                        match.group(2),
                        path,
                        "runtime",
                        True,
                    )
                )
                continue
            reason = "unpinned"
        observations.append(
            {
                "observation_type": "manifest_entry_unresolved",
                "path": path,
                "line": line_number,
                "reason": reason,
            }
        )
    return ParseResult(tuple(packages), tuple(observations))


def parse_uv_lock(text: str, path: str) -> ParseResult:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return ParseResult((), ({"observation_type": "config_parse_failed", "path": path},))
    if data.get("version") != 1:
        return ParseResult(
            (),
            (
                {
                    "observation_type": "lockfile_version_unsupported",
                    "path": path,
                    "found": data.get("version"),
                },
            ),
        )
    packages: list[Package] = []
    for entry in data.get("package", []):
        if not isinstance(entry, dict):
            continue
        source = entry.get("source")
        if isinstance(source, dict) and source.get("type") in ("editable", "virtual"):
            continue
        name = entry.get("name")
        version = entry.get("version")
        if isinstance(name, str) and isinstance(version, str):
            packages.append(
                Package(
                    "pypi",
                    normalise_pypi_name(name),
                    version,
                    path,
                    "runtime",
                    True,
                    _uv_source_is_public_registry(source),
                )
            )
    return ParseResult(tuple(packages), ())


def parse_package_json(text: str, path: str) -> ParseResult:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ParseResult((), ({"observation_type": "config_parse_failed", "path": path},))
    packages: list[Package] = []
    for section, scope in (
        ("dependencies", "runtime"),
        ("devDependencies", "development"),
        ("optionalDependencies", "unknown"),
    ):
        entries = data.get(section, {})
        if not isinstance(entries, dict):
            continue
        for name, specifier in entries.items():
            if isinstance(name, str) and isinstance(specifier, str):
                packages.append(
                    Package(
                        "npm", name, specifier, path, scope, semver_parse(specifier) is not None
                    )
                )
    return ParseResult(tuple(packages), ())


def parse_supported_manifest(file_name: str, text: str, path: str) -> ParseResult:
    if file_name == "requirements.txt":
        return parse_requirements(text, path)
    if file_name == "uv.lock":
        return parse_uv_lock(text, path)
    if file_name == "package.json":
        return parse_package_json(text, path)
    return ParseResult((), ())
