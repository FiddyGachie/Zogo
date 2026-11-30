"""AST lint: modules under services/api/zogo_api/routes must not import a SQLAlchemy session or
engine, nor ``platform_core.db`` (Requirement 6.2). No database connection is made."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROUTES_DIR = Path(__file__).resolve().parents[2] / "services" / "api" / "zogo_api" / "routes"
BANNED_ROOTS = ("sqlalchemy", "platform_core.db")
DYNAMIC_IMPORTS = frozenset({"__import__", "import_module"})


def _banned(module: str) -> bool:
    return any(module == root or module.startswith(f"{root}.") for root in BANNED_ROOTS)


def find_violations(source: str) -> list[str]:
    violations: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            violations += [f"import {a.name}" for a in node.names if _banned(a.name)]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if _banned(node.module):
                violations.append(f"from {node.module} import ...")
            elif node.module == "platform_core" and any(a.name == "db" for a in node.names):
                violations.append("from platform_core import db")
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name in DYNAMIC_IMPORTS:
                violations.append(f"dynamic import via {name}()")
    return violations


@pytest.mark.parametrize(
    "source",
    [
        "from sqlalchemy.orm import Session",
        "from sqlalchemy import create_engine",
        "import sqlalchemy.ext.asyncio",
        "from sqlalchemy.engine import Engine",
        "from platform_core.db.engine import create_engine",
        "from platform_core import db",
        "import importlib\nimportlib.import_module('sqlalchemy.orm')",
        "def f():\n    return __import__('sqlalchemy')",
    ],
)
def test_lint_flags_session_engine_and_dynamic_imports(source: str) -> None:
    assert find_violations(source)


@pytest.mark.parametrize(
    "source",
    [
        "from platform_core.request_context import RequestContext",
        "from fastapi import APIRouter",
        "from ..dependencies import require",
    ],
)
def test_lint_accepts_service_level_imports(source: str) -> None:
    assert find_violations(source) == []


def test_route_modules_import_no_session_or_engine() -> None:
    modules = sorted(ROUTES_DIR.glob("*.py"))
    assert modules, f"no route modules found under {ROUTES_DIR}"
    offenders = {
        path.name: found
        for path in modules
        if (found := find_violations(path.read_text(encoding="utf-8")))
    }
    assert not offenders, f"route modules import a session or engine: {offenders}"
