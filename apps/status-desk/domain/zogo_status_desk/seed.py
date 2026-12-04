from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import create_engine, text

FIXED_COMPONENT_IDS = (
    UUID("10000000-0000-0000-0000-000000000001"),
    UUID("10000000-0000-0000-0000-000000000002"),
    UUID("10000000-0000-0000-0000-000000000003"),
)
FIXED_TENANT_ID = UUID("00000000-0000-0000-0000-00000000d510")


def seed() -> int:
    if os.environ.get("ZOGO_ENV") in {"staging", "production"}:
        print("SEED_REFUSED")
        return 2
    database_url = os.environ.get("ZOGO_DATABASE_URL_STATUS_DESK")
    if not database_url:
        print("SEED_REFUSED_MISSING_DATABASE")
        return 2
    engine = create_engine(database_url)
    now = datetime.now(UTC)
    names = ("API", "Worker", "Database")
    with engine.begin() as connection:
        # Forced RLS: the policy compares against these transaction-local settings.
        connection.execute(
            text("SELECT set_config('zogo.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(FIXED_TENANT_ID)},
        )
        connection.execute(text("SELECT set_config('zogo.app_id', 'status_desk', true)"))
        for component_id, name in zip(FIXED_COMPONENT_IDS, names, strict=True):
            connection.execute(
                text("""
                INSERT INTO app_status_desk.component
                    (component_id, tenant_id, app_id, name, status, updated_at)
                VALUES (:component_id, :tenant_id, 'status_desk', :name, 'operational', :updated_at)
                ON CONFLICT (component_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    status = EXCLUDED.status,
                    updated_at = EXCLUDED.updated_at
                """),
                {
                    "component_id": component_id,
                    "tenant_id": FIXED_TENANT_ID,
                    "name": name,
                    "updated_at": now,
                },
            )
    print("STATUS_DESK_SEED_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(seed())
