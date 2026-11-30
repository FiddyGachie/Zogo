from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]


def validate(obj: object, schema_name: str) -> list[str]:
    schema_path = ROOT / "docs/evidence/schema" / f"{schema_name}.schema.json"
    if not schema_path.exists():
        return [f"malformed schema: missing {schema_name}"]
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"malformed schema: {exc}"]
    required = schema.get("required", [])
    if not isinstance(obj, dict):
        return ["value must be an object"]
    missing = [key for key in required if key not in obj]
    unknown = sorted(set(obj) - set(schema.get("properties", {}).keys()))
    findings: list[str] = []
    if missing:
        findings.append("missing required field: " + ", ".join(missing))
    if unknown:
        findings.append("unknown field: " + ", ".join(unknown))
    return findings
