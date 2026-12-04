"""Analyser_Inventory builder, validators and inventory file writer (Requirement 34.5, 34.6).

Pure: no subprocess, no network, no reads. The input is the output of the shared parser
(``zogo_cloud.ingest.parsers.parse_supported_manifest``); the only write is the inventory file
that ``write_pypi_inventory`` is asked to create. Nothing from a project reaches an analyser
except the validated ``name==version`` pairs.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from zogo_cloud.ingest.parsers import (
    Package,
    ParseResult,
    normalise_pypi_name,
    parse_supported_manifest,
)
from zogo_cloud.ingest.versions import pep440_parse

DEFAULT_MAX_PACKAGES = 3000

Ecosystem = Literal["pypi", "npm"]

# Strict, ASCII-only. ``fullmatch`` is always used, so a trailing newline never matches.
# Stricter than Requirement 34.6 in one place: ``*`` is not allowed in a pypi name.
PYPI_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,212}[A-Za-z0-9])?", re.ASCII)
PYPI_VERSION_CHARS = re.compile(r"[A-Za-z0-9.!_-]{1,64}", re.ASCII)
NPM_NAME = re.compile(
    r"(?:@[a-z0-9~][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*",
    re.ASCII,
)
NPM_NAME_MAX = 214
NPM_VERSION = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z.-]{1,64})?(?:\+[0-9A-Za-z.-]{1,64})?",
    re.ASCII,
)
# The only shape that may appear in an inventory file line.
INVENTORY_LINE = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,212}[A-Za-z0-9])?==[A-Za-z0-9.!_-]{1,64}",
    re.ASCII,
)

_NON_REGISTRY_PREFIXES = (
    "git",
    "http:",
    "https:",
    "file:",
    "link:",
    "workspace:",
    "npm:",
    "github:",
    "gitlab:",
    "bitbucket:",
    "gist:",
    "portal:",
    ".",
    "/",
    "~",
)
_NON_REGISTRY_OBSERVATION_REASONS = frozenset({"url", "editable"})


@dataclass(frozen=True, order=True)
class InventoryEntry:
    ecosystem: Ecosystem
    name: str
    version: str


@dataclass(frozen=True)
class Inventory:
    entries: tuple[InventoryEntry, ...]
    skipped: Mapping[str, int] = field(default_factory=dict)
    limits_hit: tuple[str, ...] = ()
    not_audited_count: int = 0

    def for_ecosystem(self, ecosystem: Ecosystem) -> tuple[InventoryEntry, ...]:
        return tuple(e for e in self.entries if e.ecosystem == ecosystem)


def valid_pypi_name(name: str) -> bool:
    return PYPI_NAME.fullmatch(name) is not None


def valid_pypi_version(version: str) -> bool:
    if PYPI_VERSION_CHARS.fullmatch(version) is None:
        return False
    parsed = pep440_parse(version)
    return parsed is not None and getattr(parsed, "local", "x") is None


def valid_npm_name(name: str) -> bool:
    return len(name) <= NPM_NAME_MAX and NPM_NAME.fullmatch(name) is not None


def valid_npm_version(version: str) -> bool:
    return NPM_VERSION.fullmatch(version) is not None


def _is_non_registry_specifier(version: str) -> bool:
    lowered = version.strip().lower()
    if "://" in lowered or lowered.startswith(_NON_REGISTRY_PREFIXES):
        return True
    # npm "owner/repo" GitHub shorthand.
    return re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+(?:#.*)?", lowered) is not None


def _validate(package: Package) -> tuple[InventoryEntry | None, str | None]:
    """Return the entry, or the reason it is skipped."""
    if not package.registry_source:
        return None, "non_registry_source"
    if package.ecosystem == "npm" and _is_non_registry_specifier(package.version):
        return None, "non_registry_source"
    if not package.resolved:
        return None, "unresolved"
    if package.ecosystem == "pypi":
        name = normalise_pypi_name(package.name)
        if not valid_pypi_name(name):
            return None, "invalid_name"
        if not valid_pypi_version(package.version):
            return None, "invalid_version"
        return InventoryEntry("pypi", name, package.version), None
    if not valid_npm_name(package.name):
        return None, "invalid_name"
    if not valid_npm_version(package.version):
        return None, "invalid_version"
    return InventoryEntry("npm", package.name, package.version), None


def build_inventory(
    parsed: Iterable[ParseResult],
    *,
    max_packages: int = DEFAULT_MAX_PACKAGES,
) -> Inventory:
    """Build the inventory from parser output.

    Duplicates are removed by ``(ecosystem, name, version)``; invalid and non-registry
    entries are skipped with a counted reason; the first ``max_packages`` entries in sorted
    order are kept and the rest set ``limits_hit`` to ``("max_packages",)``.
    """
    if max_packages < 0:
        raise ValueError("max_packages must not be negative")
    skipped: Counter[str] = Counter()
    seen: set[InventoryEntry] = set()
    for result in parsed:
        for observation in result.observations:
            if observation.get("reason") in _NON_REGISTRY_OBSERVATION_REASONS:
                skipped["non_registry_source"] += 1
        for package in result.packages:
            entry, reason = _validate(package)
            if entry is not None:
                seen.add(entry)
            elif reason is not None:
                skipped[reason] += 1
    ordered = tuple(sorted(seen))
    kept = ordered[:max_packages]
    over = len(ordered) - len(kept)
    return Inventory(
        entries=kept,
        skipped=dict(sorted(skipped.items())),
        limits_hit=("max_packages",) if over else (),
        not_audited_count=over + sum(skipped.values()),
    )


def build_inventory_from_manifests(
    manifests: Sequence[tuple[str, str, str]],
    *,
    max_packages: int = DEFAULT_MAX_PACKAGES,
) -> Inventory:
    """``manifests`` holds ``(file_name, text, path)`` of content already stored by ingest."""
    return build_inventory(
        (parse_supported_manifest(name, text, path) for name, text, path in manifests),
        max_packages=max_packages,
    )


def inventory_file_text(entries: Iterable[InventoryEntry]) -> str:
    """The inventory file content: sorted ``name==version`` lines of pypi entries only."""
    lines: list[str] = []
    for entry in sorted(entries):
        if entry.ecosystem != "pypi":
            continue
        line = f"{entry.name}=={entry.version}"
        if INVENTORY_LINE.fullmatch(line) is None or not (
            valid_pypi_name(entry.name) and valid_pypi_version(entry.version)
        ):
            raise ValueError("inventory entry failed validation")
        lines.append(line)
    return "".join(f"{line}\n" for line in dict.fromkeys(lines))


def write_pypi_inventory(entries: Iterable[InventoryEntry], path: Path) -> int:
    """Create ``path`` exclusively with the inventory lines; returns the line count."""
    text = inventory_file_text(entries)
    with path.open("x", encoding="ascii", newline="\n") as handle:
        handle.write(text)
    return text.count("\n")
