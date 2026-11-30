"""The one ``.env`` loader used by tests, scripts and Alembic.

It never overrides a variable that is already set and never prints or logs a value.
``ZOGO_SKIP_DOTENV=1`` is honored only by the root ``tests/conftest.py`` for offline unit runs
(``honor_skip=True``). Everything else ignores it and warns on stderr.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, MutableMapping
from pathlib import Path
from typing import TextIO

SKIP_VARIABLE = "ZOGO_SKIP_DOTENV"


def load_dotenv(path: Path, environ: MutableMapping[str, str] | None = None) -> int:
    """Load KEY=VALUE lines from ``path`` into ``environ`` without overriding existing keys.

    Returns the number of variables set. A missing file is a no-op. Supports blank lines, ``#``
    comment lines, an optional ``export `` prefix and matching single or double quotes around the
    value. No interpolation and no inline comments.
    """
    target: MutableMapping[str, str] = os.environ if environ is None else environ
    if not path.is_file():
        return 0
    loaded = 0
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key or any(ch.isspace() for ch in key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key not in target:
            target[key] = value
            loaded += 1
    return loaded


def load_project_dotenv(
    root: Path,
    environ: MutableMapping[str, str] | None = None,
    *,
    honor_skip: bool = False,
) -> int:
    """Load ``<root>/.env`` and return the count loaded.

    ``ZOGO_SKIP_DOTENV`` is ignored unless ``honor_skip=True``; only the offline unit-test
    bootstrap passes that. Alembic, scripts and integration tests never do, so a flag leaked into
    a shared shell cannot hide the real ``.env`` from them.
    """
    target: MutableMapping[str, str] = os.environ if environ is None else environ
    if honor_skip and target.get(SKIP_VARIABLE):
        return 0
    return load_dotenv(root / ".env", target)


def warn_if_skip_ignored(
    tool: str,
    environ: Mapping[str, str] | None = None,
    stream: TextIO | None = None,
) -> bool:
    """Print one stderr line naming ``ZOGO_SKIP_DOTENV`` (never a value) when it is set."""
    source = os.environ if environ is None else environ
    if not source.get(SKIP_VARIABLE):
        return False
    out = sys.stderr if stream is None else stream
    print(f"{tool}: {SKIP_VARIABLE} is set and was ignored; .env is always loaded here", file=out)
    return True
