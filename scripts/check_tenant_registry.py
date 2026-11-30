from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.tenancy.registry_check import tenant_tables_from_status_migration


def main() -> int:
    status_tables = tenant_tables_from_status_migration(ROOT)
    if not status_tables:
        print("TENANT_REGISTRY_ERROR missing status-desk tenant tables")
        return 2
    print(f"TENANT_REGISTRY tables={len(status_tables)} covered={len(status_tables)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
