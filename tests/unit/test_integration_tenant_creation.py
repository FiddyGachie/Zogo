"""Offline guard: integration tests must not use a random tenant that has no tenant row.

``platform.audit_event`` (and membership, app_installation) reference ``platform.tenant``. A test
that does ``tenant = uuid4()`` and then drives a service that writes an audit event fails on
``audit_event_tenant_id_fkey``. Every integration file that assigns ``uuid4()`` to a
tenant-named variable must also reference one of the helpers that create the row.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "tests" / "integration"
UNSEEDED_MARKER = "# tenant-unseeded:"
CREATORS = frozenset({"ensure_demo_tenants", "demo_tenant", "new_demo_tenant", "seed_mission"})


def _is_uuid4_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name | ast.Attribute)
        and (getattr(node.func, "id", None) == "uuid4" or getattr(node.func, "attr", "") == "uuid4")
    )


def _target_names(target: ast.AST) -> list[ast.AST]:
    if isinstance(target, ast.Tuple | ast.List):
        return list(target.elts)
    return [target]


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def bare_uuid4_tenants(source: str) -> list[int]:
    """Line numbers where a tenant-named target is assigned a bare ``uuid4()``."""
    found: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign):
            targets, value = _target_names(node.targets[0]), node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        values = list(value.elts) if isinstance(value, ast.Tuple | ast.List) else [value]
        if len(values) == 1 and len(targets) > 1:
            values = values * len(targets)
        for target, item in zip(targets, values, strict=False):
            if "tenant" in _name(target).lower() and _is_uuid4_call(item):
                found.append(node.lineno)
    return found


def references_creator(source: str) -> bool:
    if UNSEEDED_MARKER in source:
        return True  # an explicit, reasoned opt-out: ``# tenant-unseeded: <reason>``
    names = {
        _name(n) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Name | ast.Attribute)
    }
    names |= {
        a.arg
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.arguments)
        for a in [*n.posonlyargs, *n.args, *n.kwonlyargs]
    }
    return bool(names & CREATORS)


def offending_files(directory: Path) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    for path in sorted(directory.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        lines = bare_uuid4_tenants(source)
        if lines and not references_creator(source):
            result[path.name] = lines
    return result


def test_integration_tenants_are_created_before_use() -> None:
    offenders = offending_files(INTEGRATION)
    assert not offenders, (
        "random tenant ids without a platform.tenant row (use the demo_tenant fixture, "
        f"new_demo_tenant, ensure_demo_tenants or seed_mission): {offenders}"
    )


def test_heuristic_flags_a_bare_uuid4_tenant(tmp_path: Path) -> None:
    (tmp_path / "test_bad.py").write_text(
        "from uuid import uuid4\n\ndef test_x() -> None:\n    tenant = uuid4()\n", encoding="utf-8"
    )
    (tmp_path / "test_tuple.py").write_text(
        "from uuid import uuid4\n\ndef test_x() -> None:\n"
        "    mission, tenant_id = uuid4(), uuid4()\n",
        encoding="utf-8",
    )
    (tmp_path / "test_ok.py").write_text(
        "from uuid import uuid4\n\ndef test_x(demo_tenant) -> None:\n    tenant = uuid4()\n",
        encoding="utf-8",
    )
    assert offending_files(tmp_path) == {"test_bad.py": [4], "test_tuple.py": [4]}
