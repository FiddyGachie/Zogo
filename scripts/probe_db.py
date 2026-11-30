"""Probe the admin database role capabilities. Prints only non-secret facts.

Usage: uv run python scripts/probe_db.py
Reads ZOGO_TEST_ADMIN_DATABASE_URL from the environment (repo-root .env is loaded if present).
Never prints the URL, password, or raw exception text.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from platform_core.config.dotenv import load_project_dotenv, warn_if_skip_ignored
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
VAR = "ZOGO_TEST_ADMIN_DATABASE_URL"


def _normalize(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _try(conn_url: str, sql: str) -> str:
    """Run one statement in a transaction that is always rolled back."""
    engine = create_engine(conn_url)
    try:
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text(sql))
                return "yes"
            except Exception as exc:  # noqa: BLE001
                return f"no ({type(exc).__name__})"
            finally:
                trans.rollback()
    finally:
        engine.dispose()


def main() -> int:
    warn_if_skip_ignored("probe_db")
    load_project_dotenv(ROOT)
    raw = os.environ.get(VAR)
    if not raw:
        print(f"{VAR} is not set")
        return 2
    url = _normalize(raw)
    try:
        host = urlsplit(raw).hostname or ""
        port = urlsplit(raw).port
    except ValueError:
        print("URL could not be parsed (not shown)")
        return 2
    print(f"host_looks_like_pooler: {'pooler' in host.lower() or port == 6543}")
    print(f"port: {port}")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            print(f"server_version: {conn.execute(text('show server_version')).scalar()}")
            print(f"current_user: {conn.execute(text('select current_user')).scalar()}")
            row = conn.execute(
                text(
                    "select rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                    "from pg_roles where rolname = current_user"
                )
            ).one()
            for name, val in zip(
                ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb"), row, strict=True
            ):
                print(f"{name}: {val}")
            schemas = conn.execute(
                text(
                    "select nspname from pg_namespace "
                    "where nspname not like 'pg\\_%' and nspname <> 'information_schema' "
                    "order by 1"
                )
            ).scalars()
            print(f"schemas: {', '.join(schemas)}")
    except Exception as exc:  # noqa: BLE001
        print(f"connection_or_query_failed: {type(exc).__name__} (details masked)")
        return 1
    finally:
        engine.dispose()
    print(f"can_create_schema: {_try(url, 'create schema zogo_probe_schema')}")
    print(f"can_create_role: {_try(url, 'create role zogo_probe_role nologin')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
