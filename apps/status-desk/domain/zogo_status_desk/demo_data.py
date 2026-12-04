from __future__ import annotations

from uuid import UUID

FIXED_TENANT_ID = UUID("00000000-0000-0000-0000-00000000d510")


def component_rows() -> list[dict[str, object]]:
    return [
        {
            "component_id": "10000000-0000-0000-0000-000000000001",
            "name": "API",
            "status": "operational",
        },
        {
            "component_id": "10000000-0000-0000-0000-000000000002",
            "name": "Worker",
            "status": "operational",
        },
        {
            "component_id": "10000000-0000-0000-0000-000000000003",
            "name": "Database",
            "status": "operational",
        },
    ]
