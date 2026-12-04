"""Readiness evaluation (Requirements 10.2 to 10.5, 10.9).

Returns only fixed strings. Nothing from an exception, setting or host reaches the result.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from platform_core.db import AppEngines
from platform_core.db.readiness import (
    DEFAULT_TIMEOUT_SECONDS,
    DatabaseReadiness,
    SqlReadinessProbe,
    head_provider_for,
)
from platform_core.registry import AppLoadResult
from starlette.concurrency import run_in_threadpool

CheckValue = Literal["ok", "fail"]
ReadinessProbe = Callable[[], DatabaseReadiness]

# skeleton/api/zogo_api/readiness.py -> repository root (parents[3])
MIGRATIONS_DIR: Final = Path(__file__).resolve().parents[3] / "skeleton" / "migrations"


@dataclass(frozen=True)
class ReadinessReport:
    database: bool
    migrations: bool
    apps: bool

    @property
    def ready(self) -> bool:
        return self.database and self.migrations and self.apps


def build_probe(engines: AppEngines | None) -> ReadinessProbe:
    return SqlReadinessProbe(
        engines.platform if engines is not None else None, head_provider_for(MIGRATIONS_DIR)
    )


async def evaluate_readiness(
    probe: ReadinessProbe,
    load_result: AppLoadResult,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> ReadinessReport:
    """Run the blocking probe in the thread pool within ``timeout_seconds``.

    A timeout reports the database and migrations as failed. The apps check is ``ok`` only when
    the loader recorded no failure, so every discovered App_Definition loaded.
    """
    apps_ok = load_result.ok
    try:
        result = await asyncio.wait_for(run_in_threadpool(probe), timeout=timeout_seconds)
    except Exception:  # timeout or any probe error: report fail, never the cause
        return ReadinessReport(database=False, migrations=False, apps=apps_ok)
    return ReadinessReport(database=result.database, migrations=result.migrations, apps=apps_ok)
