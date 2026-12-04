"""Deterministic secret detection and redaction for ZOGO Cloud."""

from __future__ import annotations

import hashlib
import hmac
import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SecretHit:
    rule_id: str
    line: int
    col_start: int
    col_end: int
    fingerprint: str


@dataclass(frozen=True)
class RedactionResult:
    text: str
    redactions: tuple[dict[str, object], ...]


_PATTERNS = (
    ("SEC-01", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("SEC-02", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,255}")),
    (
        "SEC-03",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----"),
    ),
    ("SEC-04", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}")),
)
_ASSIGNMENT = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*[\"']?([^\"'\s]{20,200})"
)
_PLACEHOLDER = re.compile(r"example|changeme|placeholder|xxxx|\*\*\*\*", re.IGNORECASE)


def _entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def fingerprint(value: str, key: bytes) -> str:
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def scan(text: str, key: bytes = b"\0" * 32) -> list[SecretHit]:
    hits: list[SecretHit] = []
    for rule_id, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0)
            if rule_id == "SEC-01" and value == "AKIAIOSFODNN7EXAMPLE":
                continue
            line = text.count("\n", 0, match.start()) + 1
            hits.append(
                SecretHit(
                    rule_id,
                    line,
                    match.start(),
                    match.end(),
                    fingerprint(value, key),
                )
            )
    for match in _ASSIGNMENT.finditer(text):
        value = match.group(2)
        if _PLACEHOLDER.search(value) or _entropy(value) < 4.0:
            continue
        line = text.count("\n", 0, match.start()) + 1
        hits.append(
            SecretHit(
                "SEC-05",
                line,
                match.start(2),
                match.end(2),
                fingerprint(value, key),
            )
        )
    return sorted(hits, key=lambda hit: (hit.line, hit.col_start, hit.rule_id))


def redact(text: str, key: bytes = b"\0" * 32) -> RedactionResult:
    hits = scan(text, key)
    replacements: list[dict[str, object]] = []
    cursor = 0
    output: list[str] = []
    for hit in sorted(hits, key=lambda item: item.col_start):
        if hit.col_start < cursor:
            continue
        output.append(text[cursor : hit.col_start])
        output.append(f"[REDACTED:{hit.rule_id}]")
        replacements.append(
            {"rule_id": hit.rule_id, "line": hit.line, "fingerprint": hit.fingerprint}
        )
        cursor = hit.col_end
    output.append(text[cursor:])
    return RedactionResult("".join(output), tuple(replacements))


def sanitise_untrusted(text: str, max_len: int) -> str:
    cleaned = "".join(
        char if char in ("\n", "\t") or ord(char) >= 32 else "\ufffd" for char in text
    )
    return cleaned[:max_len].encode("utf-8", "ignore").decode("utf-8")[:max_len]
