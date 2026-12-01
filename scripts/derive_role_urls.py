"""Print PROPOSED application role URLs derived from ZOGO_MIGRATION_DATABASE_URL.

Usage: uv run python scripts/derive_role_urls.py
Passwords are never printed: each URL carries the literal placeholder ``<password>``. The
derivation only swaps the user name (``<user>.<project-ref>`` becomes ``<role>.<project-ref>``).
It is a proposal. Verify the form with your provider by connecting once before relying on it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from platform_core.db.migrations_support import (
    MIGRATION_URL_VARIABLE,
    ROLE_PASSWORD_VARIABLES,
    derive_role_url,
)

ROOT = Path(__file__).resolve().parent.parent
URL_VARIABLES = {
    "zogo_platform": "ZOGO_DATABASE_URL",
    "zogo_app_cloud": "ZOGO_DATABASE_URL_CLOUD",
    "zogo_app_home": "ZOGO_DATABASE_URL_HOME",
    "zogo_app_status_desk": "ZOGO_DATABASE_URL_STATUS_DESK",
}
# Password variable per role. Status Desk has its own migration tree, so it is not in
# ROLE_PASSWORD_VARIABLES (the root migration would try to ALTER a role it has not created yet).
PASSWORD_VARIABLES = {
    **ROLE_PASSWORD_VARIABLES,
    "zogo_app_status_desk": "ZOGO_DB_PASSWORD_STATUS_DESK",
}


def main() -> int:
    warn_if_skip_ignored("derive_role_urls")
    load_project_dotenv(ROOT)
    raw = os.environ.get(MIGRATION_URL_VARIABLE, "").strip()
    if not raw:
        print(f"{MIGRATION_URL_VARIABLE} is not set")
        return 2
    for role, variable in URL_VARIABLES.items():
        print(f"{variable}={derive_role_url(raw, role)}")
        print(f"#   password variable for the migration: {PASSWORD_VARIABLES[role]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
