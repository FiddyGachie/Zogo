"""Analyser_Registry: the in-code table of analysers (Requirement 34 criterion 3).

Status of the constants in this module:

* ``pinned_version`` is ``None`` for every entry. Pins are written only by task 41.6,
  after the compatibility probes Z1 to Z12 have passed and are recorded in
  ``docs/compatibility.md``. Until then ``cloud_zip_audit`` fails with ``analyser_unavailable``.
* ``ADVISORY_HOST_ALLOWLIST`` and every entry's ``advisory_hosts`` are EMPTY until probe Z1
  has observed the hosts on the target machine. An empty allowlist permits no connection.
* Entries are code, not configuration. Nothing here reads settings or the environment.

Argv templates are fixed token lists for ``subprocess`` without a shell. A ``{placeholder}``
only ever stands as a whole token that is the value of a fixed option, so it can never become
an option itself, and ``render_argv`` refuses values that begin with ``-``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

Ecosystem = Literal["pypi", "npm"]

# Empty until probe Z1 (task 41.6). Host names only; port 443 is implied.
ADVISORY_HOST_ALLOWLIST: frozenset[str] = frozenset()

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


@dataclass(frozen=True)
class AnalyserEntry:
    tool_name: str
    ecosystem: Ecosystem
    # ``None`` until task 41.6 writes the pin.
    pinned_version: str | None
    # Fixed argument list with whole-token placeholders; ``None`` for in-process clients.
    argv_template: tuple[str, ...] | None
    # In-process clients define their requests in their own module: the OSV client's
    # requests live only in `analysis/osv_client.py` (task 41, spec conflict K10), the one
    # Cloud module allowed a non-GET method.
    # Hosts observed by probe Z1; empty until then.
    advisory_hosts: tuple[str, ...]


_PIP_AUDIT = AnalyserEntry(
    tool_name="pip-audit",
    ecosystem="pypi",
    pinned_version=None,
    argv_template=(
        "pip-audit",
        "--requirement",
        "{inventory_file}",
        "--no-deps",
        "--disable-pip",
        "--format",
        "json",
        "--progress-spinner",
        "off",
        "--cache-dir",
        "{scratch}",
    ),
    advisory_hosts=(),
)

_OSV_CLIENT = AnalyserEntry(
    tool_name="zogo-osv-client",
    ecosystem="npm",
    pinned_version=None,
    argv_template=None,
    advisory_hosts=(),
)

ANALYSER_REGISTRY: Mapping[str, AnalyserEntry] = MappingProxyType(
    {_PIP_AUDIT.tool_name: _PIP_AUDIT, _OSV_CLIENT.tool_name: _OSV_CLIENT}
)


def analyser_for_ecosystem(ecosystem: Ecosystem) -> AnalyserEntry:
    for entry in ANALYSER_REGISTRY.values():
        if entry.ecosystem == ecosystem:
            return entry
    raise KeyError(ecosystem)  # pragma: no cover - both ecosystems are registered


def is_pinned(entry: AnalyserEntry) -> bool:
    return entry.pinned_version is not None


def render_argv(entry: AnalyserEntry, values: Mapping[str, str]) -> list[str]:
    """Fill the whole-token placeholders of a subprocess template.

    Each value must be a non-empty single-line string that does not start with ``-`` and has
    no NUL. Extra or missing placeholder values raise ``ValueError``.
    """
    template = entry.argv_template
    if template is None:
        raise ValueError("analyser has no argv template")
    needed = {m.group(1) for token in template for m in _PLACEHOLDER.finditer(token)}
    if set(values) != needed:
        raise ValueError("placeholder values do not match the template")
    argv: list[str] = []
    for token in template:
        match = _PLACEHOLDER.fullmatch(token)
        if match is None:
            argv.append(token)
            continue
        value = values[match.group(1)]
        if not value or value.startswith("-") or any(c in value for c in "\0\r\n"):
            raise ValueError("unsafe placeholder value")
        argv.append(value)
    return argv
