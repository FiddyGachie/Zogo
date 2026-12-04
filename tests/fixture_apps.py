"""Load the ``reference_third`` fixture distribution through its own ``pyproject.toml``.

The fixture is deliberately not installed into the shared environment: installing it would make
every local API start require its per-app variables. Instead the entry point is read from the
fixture's own ``[project.entry-points."zogo.apps"]`` table and passed to ``load_apps`` through its
``discover`` seam, so the loader still runs its real code path. No file under
``skeleton/packages/`` or
``skeleton/api/`` names the fixture.
"""

from __future__ import annotations

import tomllib
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Final

from platform_core.registry.loader import EntryPointLike

FIXTURE_DIR: Final = Path(__file__).resolve().parent / "fixtures" / "reference_third"
FIXTURE_APP_ID: Final = "reference_third"


def fixture_entry_points(group: str) -> list[EntryPointLike]:
    """Entry points the fixture's pyproject declares for ``group``.

    Loading them needs ``FIXTURE_DIR`` on ``sys.path``: use ``monkeypatch.syspath_prepend``.
    """
    data = tomllib.loads((FIXTURE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    table: dict[str, str] = data["project"]["entry-points"].get(group, {})
    return [EntryPoint(name=name, value=value, group=group) for name, value in table.items()]
