from __future__ import annotations

import os
import sys
from time import monotonic

try:
    import psycopg
except ImportError:
    print("DATABASE_NOT_AWAKE")
    raise SystemExit(1)


def main() -> int:
    url = os.environ.get("ZOGO_TEST_DATABASE_URL") or os.environ.get("ZOGO_DATABASE_URL")
    if not url:
        print("DATABASE_NOT_AWAKE")
        return 1
    started = monotonic()
    try:
        with psycopg.connect(url, connect_timeout=2) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
    except Exception:
        print("DATABASE_NOT_AWAKE")
        return 1
    if monotonic() - started > 2:
        print("DATABASE_NOT_AWAKE")
        return 1
    print("DATABASE_AWAKE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
