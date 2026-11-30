"""Reset a TEST database by dropping the ZOGO schemas. Destructive and tightly guarded.

Use this when ``alembic downgrade base`` cannot finish on a dirty test database (for example
``DependentObjectsStillExist`` after earlier failed migration cycles). After it runs, apply
``alembic upgrade head`` again.

Drops, with CASCADE, exactly these schemas and nothing else:
``platform``, ``app_cloud``, ``app_home``, ``app_status_desk``, ``zogo_migrations``.
It never touches Supabase schemas (``auth``, ``storage``, ``public``, ...) and never drops or
alters roles. Roles are cluster-level and survive; the migrations handle them idempotently.

Refuses to run unless ALL of these hold:
  1. ``ZOGO_ENV`` is ``test`` or ``local``.
  2. ``ZOGO_ALLOW_DESTRUCTIVE_TESTS=1``.
  3. ``platform.tenant``, if it exists, holds only ``is_demo`` tenants (no real tenant data).
  4. ``ZOGO_MIGRATION_DATABASE_URL`` is set.

Reads ``ZOGO_MIGRATION_DATABASE_URL`` from the environment; the repo-root ``.env`` is loaded
through the shared loader (``platform_core.config.dotenv``) unless ``ZOGO_SKIP_DOTENV`` is set.
Prints only schema names and guard results. Never prints the URL, a password or raw driver errors.

Usage (PowerShell):
    $env:ZOGO_ENV = "test"; $env:ZOGO_ALLOW_DESTRUCTIVE_TESTS = "1"
    uv run python scripts/reset_test_database.py
    uv run python scripts/reset_test_database.py --dry-run   # guards only, drops nothing
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
URL_VAR = "ZOGO_MIGRATION_DATABASE_URL"
ALLOWED_ENVS = frozenset({"test", "local"})
ZOGO_SCHEMAS: tuple[str, ...] = (
    "platform",
    "app_cloud",
    "app_home",
    "app_status_desk",
    "zogo_migrations",
)


class GuardError(Exception):
    """A guard refused the reset. The message is safe to print (no secrets)."""


def check_environment_guards(environ: Mapping[str, str]) -> str:
    """Return the database URL when the environment guards pass, else raise ``GuardError``."""
    env = environ.get("ZOGO_ENV", "").strip().lower()
    if env not in ALLOWED_ENVS:
        raise GuardError("refused: ZOGO_ENV must be 'test' or 'local'")
    if environ.get("ZOGO_ALLOW_DESTRUCTIVE_TESTS", "") != "1":
        raise GuardError("refused: ZOGO_ALLOW_DESTRUCTIVE_TESTS must be 1")
    url = environ.get(URL_VAR, "")
    if not url:
        raise GuardError(f"refused: {URL_VAR} is not set")
    return url


def check_tenant_guard(non_demo_tenant_count: int | None) -> None:
    """``None`` means ``platform.tenant`` does not exist. Any non-demo tenant refuses."""
    if non_demo_tenant_count is None:
        return
    if non_demo_tenant_count > 0:
        raise GuardError(
            f"refused: platform.tenant holds {non_demo_tenant_count} non-demo tenant(s)"
        )


def drop_statements() -> list[str]:
    """The only SQL this script runs. Schema names come from the constant tuple above."""
    return [f'DROP SCHEMA IF EXISTS "{name}" CASCADE' for name in ZOGO_SCHEMAS]


def _normalize(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    dry_run = "--dry-run" in args
    unknown = [a for a in args if a != "--dry-run"]
    if unknown:
        print("usage: reset_test_database.py [--dry-run]")
        return 2

    warn_if_skip_ignored("reset_test_database")
    load_project_dotenv(ROOT)
    try:
        url = check_environment_guards(os.environ)
    except GuardError as exc:
        print(str(exc))
        return 2

    engine = create_engine(_normalize(url))
    try:
        with engine.begin() as conn:
            exists = conn.execute(
                text("SELECT to_regclass('platform.tenant') IS NOT NULL")
            ).scalar()
            count: int | None = None
            if exists:
                # FORCE RLS would hide tenant rows from a role without BYPASSRLS and make the
                # count 0. With row_security off PostgreSQL raises instead of hiding rows, so
                # the guard fails closed ("reset failed") rather than passing on hidden data.
                conn.execute(text("SET LOCAL row_security = off"))
                count = int(
                    conn.execute(
                        text("SELECT count(*) FROM platform.tenant WHERE NOT is_demo")
                    ).scalar_one()
                )
            check_tenant_guard(count)
            print("guards passed; schemas: " + ", ".join(ZOGO_SCHEMAS))
            if dry_run:
                print("dry run: nothing dropped")
                return 0
            for statement in drop_statements():
                conn.execute(text(statement))
            print("dropped schemas: " + ", ".join(ZOGO_SCHEMAS))
    except GuardError as exc:
        print(str(exc))
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"reset failed: {type(exc).__name__} (details masked)")
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
