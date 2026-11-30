from __future__ import annotations

import ast
from pathlib import Path

from scripts.zogo_release.types import Finding


def resolve_from_import(path: Path, repo: Path, level: int, module: str | None) -> str:
    if level == 0:
        return module or ""
    rel = path.relative_to(repo).parent
    parts = list(rel.parts)
    for _ in range(level - 1):
        if parts:
            parts.pop()
    if module:
        parts.extend(module.split("."))
    return ".".join(parts)


def imported_modules(source: str, path: str) -> list[tuple[str, int]]:
    tree = ast.parse(source, filename=path)
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, getattr(node, "lineno", 0)))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.append((node.module, getattr(node, "lineno", 0)))
            for alias in node.names:
                if node.module:
                    found.append((f"{node.module}.{alias.name}", getattr(node, "lineno", 0)))
    return found
