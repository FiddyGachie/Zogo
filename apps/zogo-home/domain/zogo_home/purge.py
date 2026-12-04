"""Retention purge for ZOGO Home readings (Requirement 21.5).

Home-specific SQL lives in the Home domain. The generic platform driver
``zogo.scripts.home_purge`` discovers this module through the ``zogo.purge`` entry
point, so no platform file imports the Home domain (boundary H1/H2).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.engine import Connection

PURGE_RETENTION_ENV = "ZOGO_HOME_READING_RETENTION_DAYS"
PURGE_RETENTION_DEFAULT_DAYS = 30

# Task 24.3 replaces this sentence: the command currently reports the configured
# retention without deleting, and the deletion runs only against a connection the
# caller supplies.
PURGE_READING_SQL = """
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


def purge_readings(
    connection: Connection,
    *,
    retention_days: int,
    now: datetime,
    tenant_id: str | None = None,
) -> int:
    """Delete Readings older than the retention that no open Incident signal links to."""
    if retention_days < 1:
        raise ValueError("retention_days_must_be_positive")
    cutoff = now - timedelta(days=retention_days)
    params: dict[str, object] = {"cutoff": cutoff, "tenant_id": tenant_id}
    result = connection.execute(text(PURGE_READING_SQL), params)
    return max(result.rowcount, 0)


@dataclass(frozen=True)
class HomePurgeProvider:
    """The ``zogo.purge`` provider of the ``home`` app."""

    app_id: str = "home"
    retention_env: str = PURGE_RETENTION_ENV
    retention_default_days: int = PURGE_RETENTION_DEFAULT_DAYS
    purge: Callable[..., int] = purge_readings

    def retention_days(self) -> int:
        raw = os.environ.get(self.retention_env)
        days = int(raw) if raw is not None else self.retention_default_days
        if days < 1:
            raise ValueError("retention_days_must_be_positive")
        return days


def build_purge_provider() -> HomePurgeProvider:
    """Entry point target for the ``zogo.purge`` group."""
    return HomePurgeProvider()
