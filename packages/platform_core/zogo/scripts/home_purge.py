"""Retention purge for ZOGO Home readings."""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.engine import Connection


def purge_readings(
    connection: Connection,
    *,
    retention_days: int,
    now: datetime,
    tenant_id: str | None = None,
) -> int:
    if retention_days < 1:
        raise ValueError("retention_days_must_be_positive")
    cutoff = now - timedelta(days=retention_days)
    params: dict[str, object] = {"cutoff": cutoff, "tenant_id": tenant_id}
    result = connection.execute(
        text(
            """
            DELETE FROM app_home.home_reading r
            WHERE r.received_at < :cutoff
              AND NOT EXISTS (
                SELECT 1
                FROM app_home.home_incident_signal s
                JOIN app_home.home_incident i
                  ON i.tenant_id = s.tenant_id
                 AND i.app_id = s.app_id
                 AND i.incident_id = s.incident_id
                WHERE s.tenant_id = r.tenant_id
                  AND s.app_id = r.app_id
                  AND s.sensor_id = r.sensor_id
                  AND s.event_id = r.event_id
                  AND i.status IN ('open', 'acknowledged')
              )
              AND (
                CAST(:tenant_id AS uuid) IS NULL
                OR r.tenant_id = CAST(:tenant_id AS uuid)
              )
            """
        ),
        params,
    )
    return max(result.rowcount, 0)


def main() -> int:
    retention = int(os.environ.get("ZOGO_HOME_READING_RETENTION_DAYS", "30"))
    print(f"ZOGO Home purge is configured for {retention} days.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
