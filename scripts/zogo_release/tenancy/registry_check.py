from __future__ import annotations

import ast
import re
from pathlib import Path


def tenant_tables_from_status_migration(root: Path) -> set[str]:
    found: set[str] = set()
    migration = root / "domains/status-desk/migrations/versions/0001_status_desk_schema.py"
    if not migration.exists():
        return found
    text = migration.read_text(encoding="utf-8")
    for match in re.finditer(r'sa\.Column\("tenant_id"', text):
        found.add("app_status_desk.tenant_id")
    # Table names are discovered from op.create_table calls in the migration.
    for match in re.finditer(r'op\.create_table\(\s*"([^"]+)"', text):
        found.add(f"app_status_desk.{match.group(1)}")
    return found
