"""Seed the demo tenants. Usage: ``uv run python -m zogo.scripts.seed``.

Needs ``ZOGO_ENV`` (``local`` or ``test`` only) and ``ZOGO_MIGRATION_DATABASE_URL``. The repo-root
``.env`` is loaded without overriding the environment. Writes happen as ``zogo_platform`` under
Row Level Security (see ``platform_core.seed.runner``). Prints counts only, never a URL or secret.

Exit codes: 0 seeded or already seeded, 1 refused by environment, 2 configuration error,
3 database error.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from platform_core.db.engine import DatabaseConfigError, create_engine_for_url
from platform_core.db.migrations_support import MIGRATION_URL_VARIABLE, resolve_migration_url
from platform_core.seed.runner import (
    SeedRefusedError,
    SeedRoleError,
    check_environment,
    seed_database,
)
from sqlalchemy.exc import SQLAlchemyError

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_CONFIG = 2
EXIT_DATABASE = 3

ROOT = Path(__file__).resolve().parents[4]


def main(environ: Mapping[str, str] | None = None) -> int:
    if environ is None:
        warn_if_skip_ignored("seed")
        load_project_dotenv(ROOT)
        environ = os.environ
    try:
        check_environment(environ)
    except SeedRefusedError as error:
        print(f"seed refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    try:
        url = resolve_migration_url(environ)
    except DatabaseConfigError as error:
        print(f"seed configuration error: {error}", file=sys.stderr)
        return EXIT_CONFIG
    engine = create_engine_for_url(url, variable=MIGRATION_URL_VARIABLE)
    try:
        result = seed_database(engine, environ)
    except SeedRoleError as error:
        print(f"seed failed: {error}", file=sys.stderr)
        return EXIT_DATABASE
    except SQLAlchemyError as error:
        # Never print the driver text: it can echo connection details.
        print(f"seed failed: database error ({type(error).__name__})", file=sys.stderr)
        return EXIT_DATABASE
    finally:
        engine.dispose()
    print(
        f"seed ok: created tenants={result.tenants} memberships={result.memberships} "
        f"installations={result.installations}"
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
