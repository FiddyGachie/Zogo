"""Pure parts: gate, loopback rule, pnpm conversion, cross-check and snapshot scrubbing."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

ALLOWED_ENVS: Final = frozenset({"local", "test"})
LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "localhost"})
SEVERITY_ORDER: Final = ("info", "low", "moderate", "high", "critical")

# Statuses of one scan. ``imported`` is the only one that reaches the API.
STATUS_IMPORTED: Final = "imported"
SCAN_STATUSES: Final = frozenset(
    {
        "imported",
        "tool_missing",
        "offline_unavailable",
        "tool_failed",
        "tool_unsupported",
        "format_unrecognised",
        "skipped",
    }
)


def gate(environ: Mapping[str, str]) -> str | None:
    """Message naming ``ZOGO_ENV`` unless it is ``local`` or ``test`` (fail closed)."""
    if environ.get("ZOGO_ENV", "").strip() not in ALLOWED_ENVS:
        return "ZOGO_ENV must be 'local' or 'test'; refusing to run"
    return None


def parse_api_url(value: str) -> str:
    """``--api-url`` must be plain http on 127.0.0.1 or localhost with a port. No path."""
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("--api-url is not a valid URL") from None
    if parts.scheme != "http" or parts.hostname not in LOOPBACK_HOSTS or port is None:
        raise ValueError("--api-url must be http://127.0.0.1:<port> or http://localhost:<port>")
    if parts.username or parts.password or parts.path not in {"", "/"}:
        raise ValueError("--api-url must be only scheme, loopback host and port")
    if parts.query or parts.fragment:
        raise ValueError("--api-url must be only scheme, loopback host and port")
    return f"http://{parts.hostname}:{port}"


# ----------------------------------------------------------------------- pnpm conversion


@dataclass(frozen=True)
class ConversionResult:
    output: dict[str, Any] | None
    dropped_fields: tuple[str, ...]
    gaps: tuple[str, ...]


DROPPED_FIELDS: Final = ("isDirect", "effects", "nodes", "fixAvailable", "metadata")
INSTALLED_VERSION_NOTE: Final = (
    "The installed version of each affected package is not part of the converted file; "
    "matching is under Requirement 7 criterion 10."
)


def classify_pnpm_audit(doc: object) -> str:
    """``npm_v2``, ``advisories`` or ``unrecognised`` (never guesses)."""
    if not isinstance(doc, dict):
        return "unrecognised"
    if doc.get("auditReportVersion") == 2:
        return "npm_v2"
    if "auditReportVersion" not in doc and isinstance(doc.get("advisories"), dict):
        return "advisories"
    return "unrecognised"


def _severity_rank(value: object) -> int:
    return SEVERITY_ORDER.index(value) if value in SEVERITY_ORDER else -1


def convert_pnpm_audit(doc: Mapping[str, Any]) -> ConversionResult:
    """Pnpm ``advisories`` map to the npm audit v2 shape. Copies only values present in ``doc``."""
    advisories = doc.get("advisories")
    if not isinstance(advisories, dict) or "auditReportVersion" in doc:
        return ConversionResult(None, (), ("input_is_not_the_advisories_shape",))
    gaps: list[str] = []
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for key, adv in advisories.items():
        ident = str(adv.get("id", key)) if isinstance(adv, dict) else str(key)
        if not isinstance(adv, dict):
            gaps.append(f"advisory {ident}: not an object")
            continue
        missing = [
            name
            for name in ("module_name", "severity", "title")
            if not isinstance(adv.get(name), str) or not adv.get(name)
        ]
        if "id" not in adv and "url" not in adv:
            missing.append("id_or_url")
        if missing:
            gaps.append(f"advisory {ident}: missing {', '.join(missing)}")
            continue
        groups.setdefault(str(adv["module_name"]), []).append(adv)
    vulnerabilities: dict[str, Any] = {}
    for name in sorted(groups):
        members = groups[name]
        severity = max((str(m["severity"]) for m in members), key=_severity_rank)
        ranges: list[str] = []
        for member in members:
            vv = member.get("vulnerable_versions")
            if isinstance(vv, str) and vv not in ranges:
                ranges.append(vv)
        via: list[dict[str, Any]] = []
        for member in members:
            item: dict[str, Any] = {}
            if "id" in member:
                item["source"] = member["id"]
            item["name"] = name
            item["dependency"] = name
            for out_key, in_key in (
                ("title", "title"),
                ("url", "url"),
                ("severity", "severity"),
                ("range", "vulnerable_versions"),
            ):
                if in_key in member:
                    item[out_key] = member[in_key]
            via.append(item)
        entry: dict[str, Any] = {"name": name, "severity": severity}
        if ranges:
            entry["range"] = "||".join(ranges)
        entry["via"] = via
        vulnerabilities[name] = entry
    output = {"auditReportVersion": 2, "vulnerabilities": vulnerabilities}
    return ConversionResult(output, DROPPED_FIELDS, tuple(gaps))


# ----------------------------------------------------------------------- cross-check


def string_values(doc: object) -> set[str]:
    """Every string value (and the str of every int) in a JSON document."""
    found: set[str] = set()
    stack: list[object] = [doc]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            found.add(item)
        elif isinstance(item, int) and not isinstance(item, bool):
            found.add(str(item))
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def cross_check(identifiers: Iterable[str], imported_docs: Sequence[object]) -> list[str]:
    """Identifiers of the report that occur in none of the imported files, sorted, unique."""
    known: set[str] = set()
    for doc in imported_docs:
        known |= string_values(doc)
    return sorted({i for i in identifiers if i and i not in known})


# ----------------------------------------------------------------------- scrubbing

TOKEN_PATTERNS: Final = {
    "github_token": re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}"),
    "gitlab_token": re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "bearer_value": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    "jwt_like": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
PATH_PATTERNS: Final = {
    "drive_path": re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]"),
    "home_path": re.compile(r"/home/|/Users/|\\Users\\"),
}
MIN_CANARY_LENGTH: Final = 8


def scrub_problems(text: str, *, root: str = "", secret_values: Iterable[str] = ()) -> list[str]:
    """Names (never matched text) of the rules that ``text`` breaks. Empty means clean."""
    problems: list[str] = []
    for name, pattern in {**PATH_PATTERNS, **TOKEN_PATTERNS}.items():
        if pattern.search(text):
            problems.append(name)
    if root and len(root) >= MIN_CANARY_LENGTH and root in text:
        problems.append("checkout_root")
    if any(len(v) >= MIN_CANARY_LENGTH and v in text for v in secret_values):
        problems.append("credential_value")
    return problems


def credential_values(environ: Mapping[str, str]) -> list[str]:
    """Values of the variables named in ``ZOGO_CLOUD_CREDENTIAL_REFS`` (in memory only)."""
    names = [n.strip() for n in environ.get("ZOGO_CLOUD_CREDENTIAL_REFS", "").split(",")]
    return [environ[n] for n in names if n and environ.get(n)]


def canonical_json(data: object) -> str:
    """Sorted keys, compact separators (the RFC 8785 order for the ASCII keys used here)."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ----------------------------------------------------------------------- scan records


@dataclass
class ScanOutcome:
    """One scan: how it ended and, when imported, what the API said."""

    name: str  # pip-audit, pnpm-audit, ruff
    import_format: str  # pip_audit, npm_audit, sarif
    status: str = "skipped"
    reason: str = "not_run"
    tool_version: str | None = None
    ran_at: str | None = None
    payload: Any = None  # parsed document that is sent (None unless status is imported)
    raw_file: str | None = None
    result_count: int | None = None
    import_id: str | None = None
    dropped_fields: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "scan": self.name,
            "import_format": self.import_format,
            "status": self.status,
            "reason": self.reason,
            "tool_version": self.tool_version,
            "ran_at": self.ran_at,
        }
        if self.status == STATUS_IMPORTED:
            data["result_count"] = self.result_count
            data["import_id"] = self.import_id
        if self.dropped_fields or self.gaps:
            data["dropped_fields"] = list(self.dropped_fields)
            data["gaps"] = list(self.gaps)
        if self.notes:
            data["notes"] = list(self.notes)
        return data
