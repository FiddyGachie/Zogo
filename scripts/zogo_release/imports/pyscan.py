"""AST based Python import scanner for the import-boundary rules.

Only ``ast`` nodes are inspected, so strings, comments and docstrings never
produce a violation. Nested imports (inside functions or ``try`` blocks) are
found because the whole tree is walked.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from pathlib import Path

from scripts.zogo_release.imports.rules import ImportRule, PySyntaxProblem, Violation

_PROVIDER_PREFIX = "model_gateway.providers"
_DYNAMIC_CALLS = frozenset({"eval", "exec", "__import__"})


SKIP_DIRS = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
        "__pycache__",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".hypothesis",
    }
)


def iter_files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """Sorted files below ``root`` with one of ``suffixes``, skipping vendored and build dirs."""
    found: list[Path] = []
    if not root.is_dir():
        return found
    stack = [root]
    while stack:
        current = stack.pop()
        for entry in current.iterdir():
            if entry.is_dir():
                if entry.name not in SKIP_DIRS:
                    stack.append(entry)
            elif entry.suffix in suffixes:
                found.append(entry)
    return sorted(found)


def domain_package_map(repo: Path) -> dict[str, frozenset[str]]:
    """Map each ``apps/<app>/`` folder with a ``domain/`` to the top-level packages it defines.

    Built at run time so a newly added app is covered without editing the rules.
    Folders whose name starts with ``_`` are excluded.
    """
    result: dict[str, frozenset[str]] = {}
    apps = repo / "apps"
    if not apps.is_dir():
        return result
    for child in sorted(apps.iterdir()):
        domain = child / "domain"
        if not domain.is_dir() or child.name.startswith("_"):
            continue
        packages = {f"zogo_{child.name.removeprefix('zogo-').replace('-', '_')}"}
        for entry in domain.iterdir():
            if entry.is_dir() and entry.name.startswith("zogo"):
                packages.add(entry.name)
        result[child.name] = frozenset(packages)
    return result


def resolve_from_import(path: Path, repo: Path, level: int, module: str | None) -> str:
    return resolve_relative_module(path.relative_to(repo).as_posix(), level, module)


def resolve_relative_module(rel: str, level: int, module: str | None) -> str:
    """Resolve a (possibly relative) ``from`` import against a repo relative file path."""
    if level == 0:
        return module or ""
    parts = rel.split("/")[:-1]
    for _ in range(level - 1):
        if parts:
            parts.pop()
    if module:
        parts.extend(module.split("."))
    return ".".join(parts)


def imported_modules(source: str, path: str) -> list[tuple[str, int]]:
    """Return ``(module, line)`` for every import statement in ``source``."""
    tree = _parse(source, path)
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            found.append((resolve_relative_module(path, node.level, node.module), node.lineno))
    return found


def _parse(source: str, path: str) -> ast.Module:
    try:
        return ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise PySyntaxProblem(path, exc.lineno or 0) from exc
    except ValueError as exc:  # null bytes
        raise PySyntaxProblem(path, 0) from exc


def _matches(module: str, forbidden: Iterable[str]) -> bool:
    return any(module == name or module.startswith(name + ".") for name in forbidden)


def _dynamic_calls(tree: ast.Module) -> list[tuple[str, int]]:
    """Calls to eval, exec, __import__ and importlib.import_module."""
    import_module_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "importlib" and node.level == 0:
            for alias in node.names:
                if alias.name == "import_module":
                    import_module_aliases.add(alias.asname or alias.name)
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in _DYNAMIC_CALLS:
                found.append((func.id, node.lineno))
            elif func.id in import_module_aliases:
                found.append(("importlib.import_module", node.lineno))
        elif (
            isinstance(func, ast.Attribute)
            and func.attr == "import_module"
            and isinstance(func.value, ast.Name)
            and func.value.id == "importlib"
        ):
            found.append(("importlib.import_module", node.lineno))
    return found


def scan_python(
    rel: str,
    source: str,
    rules: Mapping[str, ImportRule],
    domain_packages: Mapping[str, frozenset[str]],
) -> tuple[list[Violation], set[str]]:
    """Scan one file. Returns violations and the ids of the rules that applied.

    ``domain_packages`` maps a domain directory name to the top-level Python
    packages it defines, for example ``{"cloud": {"zogo_cloud"}}``.
    """
    tree = _parse(source, rel)
    imports = imported_modules(source, rel)
    violations: list[Violation] = []
    applied: set[str] = set()

    all_domain_pkgs = {pkg for pkgs in domain_packages.values() for pkg in pkgs}

    b1 = rules["B1"]
    if b1.applies_to(rel, "py"):
        applied.add("B1")
        forbidden = {*b1.forbidden, *all_domain_pkgs}
        for module, line in imports:
            if module.split(".", 1)[0] in forbidden:
                violations.append(Violation(rel, line, module, "B1"))

    b4 = rules["B4"]
    b8 = rules["B8"]
    if b4.applies_to(rel, "py"):
        applied.add("B4")
        own = rel.split("/")[1] if rel.count("/") >= 1 else ""
        foreign = {p for d, pkgs in domain_packages.items() if d != own for p in pkgs}
        for module, line in imports:
            if module.split(".", 1)[0] in foreign:
                violations.append(Violation(rel, line, module, "B4"))
    if b8.applies_to(rel, "py"):
        applied.add("B8")
        for module, line in imports:
            if _matches(module, b8.forbidden):
                violations.append(Violation(rel, line, module, "B8"))

    b5 = rules["B5"]
    if b5.applies_to(rel, "py") and "strands_adapter" not in rel:
        applied.add("B5")
        for module, line in imports:
            if _matches(module, b5.forbidden) or _matches(module, (_PROVIDER_PREFIX,)):
                violations.append(Violation(rel, line, module, "B5"))

    b6 = rules["B6"]
    if b6.applies_to(rel, "py"):
        applied.add("B6")
        for module, line in imports:
            if _matches(module, b6.forbidden):
                violations.append(Violation(rel, line, module, "B6"))

    b7 = rules["B7"]
    if b7.applies_to(rel, "py"):
        applied.add("B7")
        for name, line in _dynamic_calls(tree):
            violations.append(Violation(rel, line, name, "B7"))
        for module, line in imports:
            if _matches(module, ("subprocess",)):
                violations.append(Violation(rel, line, "subprocess", "B7"))

    return sorted(set(violations), key=lambda v: (v.path, v.line, v.rule, v.module)), applied
