from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class ImportRule:
    id: str
    languages: tuple[Literal["py", "ts"], ...]
    roots: tuple[str, ...]
    forbidden: tuple[str, ...]
    exceptions: dict[str, tuple[str, ...]]
