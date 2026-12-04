from __future__ import annotations

import re
from pathlib import Path

_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?app_status_desk\.(\w+)\s*\((.*?)\n\s*\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_TENANT_COLUMN = re.compile(r"^\s*tenant_id\s", re.IGNORECASE | re.MULTILINE)


def tenant_tables_from_status_migration(root: Path) -> set[str]:
    """Qualified ``app_status_desk`` tables whose CREATE TABLE body declares ``tenant_id``."""
    found: set[str] = set()
    migration = root / "apps/status-desk/domain/migrations/versions/0001_status_desk_schema.py"
    if not migration.exists():
        return found
    text = migration.read_text(encoding="utf-8")
    for match in _CREATE_TABLE.finditer(text):
        table, body = match.groups()
        if _TENANT_COLUMN.search(body):
            found.add(f"app_status_desk.{table}")
    return found
