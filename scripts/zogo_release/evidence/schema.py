"""JSON-schema validation for the evidence files under ``docs/evidence/schema``.

``validate`` returns a list of human-readable findings (empty means valid).
A finding that starts with ``MALFORMED_PREFIX`` means the schema or the input
file could not be read; callers map that to exit code 2 with ``exit_for``.
Cross-field rules that JSON Schema cannot express (sums, ordering) are checked
after the structural pass.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from jsonschema.exceptions import SchemaError  # type: ignore[import-untyped]

from scripts.zogo_release.exitcodes import Exit
from scripts.zogo_release.jsonio import MalformedInput, read_json

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_DIR = ROOT / "docs" / "evidence" / "schema"
MALFORMED_PREFIX = "malformed "
SCHEMA_NAMES = (
    "evidence-entry",
    "conformance-report",
    "transcript",
    "hosted-run",
    "check-report",
    "reuse-proof",
)


def _load_schema(schema_name: str) -> dict[str, Any] | str:
    if schema_name not in SCHEMA_NAMES:
        return f"{MALFORMED_PREFIX}schema: unknown schema name {schema_name!r}"
    path = SCHEMA_DIR / f"{schema_name}.schema.json"
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return f"{MALFORMED_PREFIX}schema: {schema_name}: {exc}"
    if not isinstance(schema, dict):
        return f"{MALFORMED_PREFIX}schema: {schema_name}: root must be an object"
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return f"{MALFORMED_PREFIX}schema: {schema_name}: {exc.message}"
    return schema


def _location(error_path: Iterable[object]) -> str:
    parts = [str(part) for part in error_path]
    return "$" + "".join(f"[{p}]" if p.isdigit() else f".{p}" for p in parts)


def _entry_rules(obj: dict[str, Any]) -> list[str]:
    findings: list[str] = []
    test_ids = obj.get("test_ids", [])
    if test_ids != sorted(test_ids):
        findings.append("$.test_ids: must be sorted")
    if "automated_test" in obj.get("evidence_kinds", []) and not test_ids:
        findings.append("$.test_ids: must not be empty when automated_test is listed")
    for index, run in enumerate(obj.get("runs", [])):
        total = run["tests_passed"] + run["tests_failed"] + run["tests_skipped"]
        if run["tests_executed"] != total:
            findings.append(f"$.runs[{index}]: tests_executed must equal passed + failed + skipped")
    return findings


def _conformance_rules(obj: dict[str, Any]) -> list[str]:
    findings: list[str] = []
    for index, row in enumerate(obj.get("rows", [])):
        total = row["cases_passed"] + row["cases_failed"] + row["cases_skipped"]
        if row["cases_total"] != total:
            findings.append(f"$.rows[{index}]: cases_total must equal passed + failed + skipped")
        if bool(row["skip_reasons"]) != (row["cases_skipped"] > 0):
            findings.append(
                f"$.rows[{index}]: skip_reasons must be non-empty exactly when cases_skipped > 0"
            )
    return findings


_SEMANTIC_RULES: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    "evidence-entry": _entry_rules,
    "conformance-report": _conformance_rules,
}


def validate(obj: object, schema_name: str) -> list[str]:
    """Return findings for ``obj`` against the named schema; empty when valid."""
    schema = _load_schema(schema_name)
    if isinstance(schema, str):
        return [schema]
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(obj), key=lambda e: [str(p) for p in e.absolute_path])
    findings = [f"{_location(e.absolute_path)}: {e.message}" for e in errors]
    if findings:
        return findings
    rule = _SEMANTIC_RULES.get(schema_name)
    if rule is not None and isinstance(obj, dict):
        return rule(obj)
    return []


def validate_file(path: Path, schema_name: str) -> list[str]:
    """Validate a JSON file; an unreadable or unparsable file is a malformed finding."""
    try:
        obj = read_json(path)
    except MalformedInput as exc:
        return [f"{MALFORMED_PREFIX}file: {path.name}: {exc}"]
    return validate(obj, schema_name)


def exit_for(findings: list[str]) -> Exit:
    """Exit 2 for a malformed schema or file, 1 for schema violations, 0 when clean."""
    if any(f.startswith(MALFORMED_PREFIX) for f in findings):
        return Exit.USAGE
    return Exit.FAILED if findings else Exit.OK
