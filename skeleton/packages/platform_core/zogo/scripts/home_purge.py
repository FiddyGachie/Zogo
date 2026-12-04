"""Generic retention purge driver (home-safety Requirement 21.5 command).

The command ``uv run python -m zogo.scripts.home_purge`` stays domain-neutral: each
domain registers a ``zogo.purge`` entry point that returns a provider (an ``app_id``,
a ``retention_env``, ``retention_days()`` and a ``purge(connection, ...)`` callable).
ZOGO Home registers ``zogo_home.purge:build_purge_provider``. No platform file
imports a domain package (boundary H1) and no platform file names Home tables
(boundary H2); the Home SQL lives in ``apps/zogo-home/domain``.

Task 24.3 completes the driver: today it reports the configured retention of every
installed provider and deletes nothing.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, cast

from platform_core.registry.loader import load_provider_factories
from sqlalchemy.engine import Connection


class PurgeProvider(Protocol):
    """The ``zogo.purge`` provider contract every domain satisfies."""

    app_id: str
    retention_env: str

    def retention_days(self) -> int: ...

    def purge(
        self,
        connection: Connection,
        *,
        retention_days: int,
        now: datetime,
        tenant_id: str | None = None,
    ) -> int: ...


def installed_providers() -> dict[str, PurgeProvider]:
    """Every installed ``zogo.purge`` provider, by entry point name."""
    return {
        name: cast(PurgeProvider, factory())
        for name, factory in load_provider_factories("zogo.purge").items()
    }


def main() -> int:
    providers = installed_providers()
    if not providers:
        print("No purge provider is installed (zogo.purge entry point).")
        return 0
    for name in sorted(providers):
        provider = providers[name]
        print(f"{name} purge is configured for {provider.retention_days()} days.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
