from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


class PathClass:
    ALLOWED = "allowed"
    CORE = "core"
    NEUTRAL = "neutral"
    UNCLASSIFIED = "unclassified"


@dataclass(frozen=True)
class PathSets:
    core: tuple[str, ...]
    allowed: tuple[str, ...]
    neutral: tuple[str, ...]
    core_carve_outs: tuple[str, ...] = ()


def normalise_path(raw: str) -> str:
    value = raw.replace("\\", "/")
    if value.startswith("./"):
        value = value[2:]
    parts = value.split("/")
    if ".." in parts:
        raise ValueError("path contains '..'")
    return "/".join(part for part in parts if part not in ("", "."))


def _substitute(pattern: str, app_id: str, slug: str) -> str:
    return pattern.replace("{app_id}", app_id).replace("{slug}", slug)


def _matches(path: str, pattern: str) -> bool:
    if "*" not in pattern:
        if pattern.endswith("/"):
            return path == pattern[:-1] or path.startswith(pattern)
        if pattern.endswith(".*"):
            stem = pattern[:-2]
            return path.startswith(stem) and "." in path[len(stem):]
        if pattern.endswith("-*"):
            return path.startswith(pattern[:-1])
        return path == pattern
    prefix, suffix = pattern.split("*", 1)
    return path.startswith(prefix) and path.endswith(suffix)


def classify(path: str, sets: PathSets, app_id: str, slug: str) -> str:
    normal = normalise_path(path)
    allowed = (*sets.allowed, *sets.core_carve_outs)
    if any(_matches(normal, _substitute(p, app_id, slug)) for p in allowed):
        return PathClass.ALLOWED
    if any(_matches(normal, p) for p in sets.neutral):
        return PathClass.NEUTRAL
    if any(_matches(normal, p) for p in sets.core):
        return PathClass.CORE
    return PathClass.UNCLASSIFIED


def load_path_sets(path: Path) -> PathSets:
    data = json.loads(path.read_text(encoding="utf-8"))
    return PathSets(
        core=tuple(str(item) for item in data["core"]),
        allowed=tuple(str(item) for item in data["allowed"]),
        neutral=tuple(str(item) for item in data["neutral"]),
        core_carve_outs=tuple(str(item) for item in data.get("core_carve_outs", [])),
    )
