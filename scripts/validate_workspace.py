#!/usr/bin/env python3
"""Lightweight workspace validation. Does not install dependencies.

Checks (platform-foundation Requirements 1.7, 1.8, 1.10):
- README setup text must not reference a Dockerfile, docker-compose file or Kubernetes manifest.
- Every ``requires-python`` lower bound must be at least the Strands Agents minimum Python.
- Every pinned dependency in ``pyproject.toml`` or ``package.json`` must appear in
  ``docs/compatibility.md``.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tomllib
from collections.abc import Iterable, Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Minimum Python of the Strands Agents SDK per platform-foundation requirements.md. A line in
# docs/compatibility.md such as "Strands Agents requires-python: >=3.10" overrides it once the
# selected release is recorded there.
DEFAULT_STRANDS_MIN_PYTHON = (3, 10)

COMPATIBILITY_DOC = Path("docs/compatibility.md")
SKIP_DIRS = {"node_modules", ".venv", ".git", "__pycache__", "dist", ".pytest_cache"}

CONTAINER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Dockerfile", re.compile(r"\bDockerfile[\w.-]*", re.IGNORECASE)),
    ("docker-compose file", re.compile(r"\bdocker-compose[\w.-]*\.ya?ml\b", re.IGNORECASE)),
    (
        "Kubernetes manifest",
        re.compile(
            r"\bkubectl\s+(?:apply|create)\b|\bk8s/|\bkubernetes/[\w./-]*\.ya?ml\b"
            r"|\bkubernetes\s+manifests?\b",
            re.IGNORECASE,
        ),
    ),
)


def _iter_files(root: Path, name: str) -> Iterator[Path]:
    for path in sorted(root.rglob(name)):
        if not SKIP_DIRS.intersection(path.relative_to(root).parts):
            yield path


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def check_readme_container_refs(root: Path) -> list[str]:
    """Req 1.7: README must not reference container or Kubernetes setup files."""
    readme = root / "README.md"
    if not readme.exists():
        return []
    errors: list[str] = []
    for lineno, line in enumerate(readme.read_text(encoding="utf-8").splitlines(), start=1):
        for label, pattern in CONTAINER_PATTERNS:
            match = pattern.search(line)
            if match:
                errors.append(
                    f"README.md:{lineno}: references {label} '{match.group(0)}' "
                    "(Docker and Kubernetes are not allowed in setup instructions)"
                )
    return errors


def parse_python_lower_bound(spec: str) -> tuple[int, int] | None:
    """Return the (major, minor) lower bound of a requires-python spec, or None if unbounded."""
    for part in spec.split(","):
        match = re.fullmatch(r"\s*(>=|==|~=|>)\s*(\d+)\.(\d+)(?:\.[\w*]+)?\s*", part)
        if match:
            major, minor = int(match.group(2)), int(match.group(3))
            if match.group(1) == ">":
                minor += 1
            return (major, minor)
    return None


def strands_min_python(root: Path) -> tuple[int, int]:
    doc = root / COMPATIBILITY_DOC
    if doc.exists():
        match = re.search(
            r"strands[^\n]*requires-python[^\n\d]*(\d+)\.(\d+)",
            doc.read_text(encoding="utf-8"),
            re.IGNORECASE,
        )
        if match:
            return (int(match.group(1)), int(match.group(2)))
    return DEFAULT_STRANDS_MIN_PYTHON


def _fmt(version: tuple[int, int]) -> str:
    return f"{version[0]}.{version[1]}"


def check_requires_python(root: Path) -> list[str]:
    """Req 1.8: requires-python must not be lower than the Strands minimum."""
    minimum = strands_min_python(root)
    errors: list[str] = []
    for path in _iter_files(root, "pyproject.toml"):
        if path.relative_to(root).as_posix() == "domains/_template/pyproject.toml":
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            errors.append(f"{_rel(path, root)}: invalid TOML: {exc}")
            continue
        spec = data.get("project", {}).get("requires-python")
        if spec is None:
            continue
        bound = parse_python_lower_bound(str(spec))
        if bound is None or bound < minimum:
            errors.append(
                f"{_rel(path, root)}: requires-python '{spec}' (lower bound "
                f"{_fmt(bound) if bound else 'none'}) is lower than the Strands Agents "
                f"minimum Python {_fmt(minimum)}"
            )
    return errors


_PY_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PY_PIN = re.compile(r"(?<![<>!~=])===?\s*[\w.*+!-]+")
_NPM_EXACT = re.compile(r"^v?\d+\.\d+\.\d+(?:[-+][\w.+-]+)?$")


def _py_requirements(data: dict[str, object]) -> Iterable[str]:
    project = data.get("project")
    if isinstance(project, dict):
        deps = project.get("dependencies", [])
        if isinstance(deps, list):
            yield from (d for d in deps if isinstance(d, str))
        optional = project.get("optional-dependencies", {})
        if isinstance(optional, dict):
            for group in optional.values():
                if isinstance(group, list):
                    yield from (d for d in group if isinstance(d, str))
    groups = data.get("dependency-groups", {})
    if isinstance(groups, dict):
        for group in groups.values():
            if isinstance(group, list):
                yield from (d for d in group if isinstance(d, str))


def pinned_dependencies(root: Path) -> list[tuple[str, str]]:
    """Return (dependency name, file) for each pinned dependency."""
    pins: list[tuple[str, str]] = []
    for path in _iter_files(root, "pyproject.toml"):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            continue
        for req in _py_requirements(data):
            name = _PY_REQ_NAME.match(req)
            if name and _PY_PIN.search(req):
                pins.append((name.group(1), _rel(path, root)))
    for path in _iter_files(root, "package.json"):
        try:
            pkg = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for section in (
            "dependencies",
            "devDependencies",
            "peerDependencies",
            "optionalDependencies",
        ):
            deps = pkg.get(section, {})
            if isinstance(deps, dict):
                for name, version in deps.items():
                    if isinstance(version, str) and _NPM_EXACT.match(version.strip()):
                        pins.append((name, _rel(path, root)))
    return pins


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def check_pins_documented(root: Path) -> list[str]:
    """Req 1.10: every pinned dependency must be listed in docs/compatibility.md."""
    pins = pinned_dependencies(root)
    if not pins:
        return []
    doc = root / COMPATIBILITY_DOC
    if not doc.exists():
        return [
            f"{COMPATIBILITY_DOC.as_posix()}: missing, but pinned dependencies exist: "
            + ", ".join(sorted({name for name, _ in pins}))
        ]
    text = _normalise(doc.read_text(encoding="utf-8"))
    errors: list[str] = []
    for name, source in pins:
        pattern = rf"(?<![\w@/-]){re.escape(_normalise(name))}(?![\w-])"
        if not re.search(pattern, text):
            errors.append(
                f"{source}: pinned dependency '{name}' is absent from "
                f"{COMPATIBILITY_DOC.as_posix()}"
            )
    return errors


def check_structure(root: Path) -> list[str]:
    """Existing structure and hook JSON checks."""
    required = [
        "SPEC.md",
        "DESIGN.md",
        "CLAUDE.md",
        "IDEA.md",
        "TASKS.md",
        ".kiro/steering/product.md",
        ".kiro/specs/mission-engine/requirements.md",
    ]
    missing = [p for p in required if not (root / p).exists()]
    if missing:
        return ["Missing required files: " + ", ".join(missing)]

    errors: list[str] = []
    for hook in (root / ".kiro/hooks").glob("*.json"):
        try:
            data = json.loads(hook.read_text(encoding="utf-8"))
            if data.get("version") != "v1" or not isinstance(data.get("hooks"), list):
                errors.append(f"{hook}: invalid Kiro hook envelope")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{hook}: {exc}")

    for spec in (root / ".kiro/specs").iterdir():
        if spec.is_dir():
            for name in ("requirements.md", "design.md", "tasks.md"):
                if not (spec / name).exists():
                    errors.append(f"{spec}: missing {name}")
    return errors


def check_mission_domain_imports(root: Path) -> list[str]:
    """Mission-domain modules must remain pure."""
    forbidden = {
        "sqlalchemy",
        "fastapi",
        "httpx",
        "boto3",
        "datetime",
        "time",
    }
    domain = root / "packages" / "mission-core" / "mission_core" / "domain"
    errors: list[str] = []
    if not domain.exists():
        return errors
    for path in sorted(domain.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            module: str | None = None
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in forbidden:
                        module = alias.name
                        break
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in forbidden:
                    module = node.module
            if module:
                errors.append(f"{_rel(path, root)}: forbidden mission-domain import '{module}'")
    return errors


def _is_boundary_fixture(path: Path, root: Path) -> bool:
    """Return True if the file is under tests/fixtures/boundaries/ (intentionally bad fixtures)."""
    fixtures_dir = (root / "tests" / "fixtures" / "boundaries").resolve()
    return str(path.resolve()).startswith(str(fixtures_dir))


def check_agent_runtime_b1(root: Path) -> list[str]:
    """B1: No Python file outside strands_adapter/ imports strands or strands_tools [R1.2]."""
    errors: list[str] = []
    # Accept both the spec-name and the installed-package-name for the adapter directory.
    strands_adapter_paths = {
        (root / "packages/agent-runtime/zogo_agent_runtime/strands_adapter").resolve(),
        (root / "packages/agent-runtime/agent_runtime/strands_adapter").resolve(),
    }
    for path in sorted(root.rglob("*.py")):
        if SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        if _is_boundary_fixture(path, root):
            continue
        resolved = path.resolve()
        if any(str(resolved).startswith(str(p)) for p in strands_adapter_paths):
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in {"strands", "strands_tools"}:
                        errors.append(
                            f"[B1] {_rel(path, root)}:{node.lineno}: "
                            f"Strands import outside strands_adapter/"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in {"strands", "strands_tools"}:
                    errors.append(
                        f"[B1] {_rel(path, root)}:{node.lineno}: "
                        f"Strands import outside strands_adapter/"
                    )
    return errors


def check_agent_runtime_b2(root: Path) -> list[str]:
    """B2: Forbidden imports from mission-core/policy/evidence/workers/api/domains [R1.3, R19.7]."""
    # These packages must NOT import from strands_adapter or model_gateway.providers.
    forbidden_dirs = (
        "packages/mission-core",
        "packages/policy",
        "packages/evidence",
        "workers",
        "services/api",
        "domains",
    )
    # Accept both the spec name and the installed package name.
    forbidden_prefixes = (
        "zogo_agent_runtime.strands_adapter",
        "agent_runtime.strands_adapter",
        "model_gateway.providers",
    )
    errors: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        if _is_boundary_fixture(path, root):
            continue
        rel = path.relative_to(root).as_posix()
        if not any(rel == d or rel.startswith(d + "/") for d in forbidden_dirs):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(
                        alias.name == p or alias.name.startswith(p + ".")
                        for p in forbidden_prefixes
                    ):
                        errors.append(
                            f"[B2] {rel}:{node.lineno}: forbidden runtime/provider "
                            f"import '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                if any(
                    node.module == p or node.module.startswith(p + ".")
                    for p in forbidden_prefixes
                ):
                    errors.append(
                        f"[B2] {rel}:{node.lineno}: forbidden runtime/provider "
                        f"import '{node.module}'"
                    )
    return errors


def check_agent_runtime_b3(root: Path) -> list[str]:
    """B3: No pyproject.toml lists strands-agents-tools [R1.4]."""
    errors: list[str] = []
    for path in _iter_files(root, "pyproject.toml"):
        if _is_boundary_fixture(path, root):
            continue
        text = _read_text(path)
        if text is None:
            continue
        if "strands-agents-tools" in text.lower():
            errors.append(
                f"[B3] {_rel(path, root)}: prohibited dependency 'strands-agents-tools'"
            )
    return errors


def check_agent_runtime_b4(root: Path) -> list[str]:
    """B4: agent-runtime and model-gateway contain no eval/exec/dynamic import/subprocess [R1.5]."""
    errors: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        if _is_boundary_fixture(path, root):
            continue
        rel = path.relative_to(root).as_posix()
        if not (
            rel.startswith("packages/agent-runtime/")
            or rel.startswith("packages/model-gateway/")
        ):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                # eval(…) / exec(…) / __import__(…) as bare names
                if isinstance(func, ast.Name) and func.id in {"eval", "exec", "__import__"}:
                    errors.append(
                        f"[B4] {rel}:{node.lineno}: prohibited dynamic call '{func.id}'"
                    )
                # importlib.import_module(…) as attribute call
                elif (
                    isinstance(func, ast.Attribute)
                    and func.attr == "import_module"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "importlib"
                ):
                    errors.append(
                        f"[B4] {rel}:{node.lineno}: prohibited dynamic call "
                        "'importlib.import_module'"
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess" or alias.name.startswith("subprocess."):
                        errors.append(
                            f"[B4] {rel}:{node.lineno}: prohibited import 'subprocess'"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module and (
                    node.module == "subprocess" or node.module.startswith("subprocess.")
                ):
                    errors.append(
                        f"[B4] {rel}:{node.lineno}: prohibited import 'subprocess'"
                    )
    return errors


# Functions that create an action_intent, action_receipt or approval in the mission engine.
_B5_FORBIDDEN_SYMBOLS = frozenset(
    {
        "create_action_intent",
        "insert_action_intent",
        "write_action_intent",
        "create_action_receipt",
        "insert_action_receipt",
        "write_action_receipt",
        "create_approval",
        "insert_approval",
        "write_approval",
        "ActionIntentRepository",
        "ActionReceiptRepository",
        "ApprovalRepository",
    }
)


def check_agent_runtime_b5(root: Path) -> list[str]:
    """B5: agent-runtime must not reference mission-engine write functions [R10.5]."""
    errors: list[str] = []
    agent_runtime_dir = root / "packages" / "agent-runtime"
    if not agent_runtime_dir.is_dir():
        return errors
    for path in _py_files(agent_runtime_dir):
        if _is_boundary_fixture(path, root):
            continue
        rel = _rel(path, root)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            # Check import statements that pull in forbidden symbols
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    name = alias.asname or alias.name
                    if name in _B5_FORBIDDEN_SYMBOLS or alias.name in _B5_FORBIDDEN_SYMBOLS:
                        errors.append(
                            f"[B5] {rel}:{node.lineno}: agent-runtime imports "
                            f"mission-engine write symbol '{alias.name}'"
                        )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in _B5_FORBIDDEN_SYMBOLS:
                        errors.append(
                            f"[B5] {rel}:{node.lineno}: agent-runtime imports "
                            f"mission-engine write symbol '{alias.name}'"
                        )
            # Check calls to forbidden function names
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name) and func.id in _B5_FORBIDDEN_SYMBOLS:
                    errors.append(
                        f"[B5] {rel}:{node.lineno}: agent-runtime calls "
                        f"mission-engine write function '{func.id}'"
                    )
                elif isinstance(func, ast.Attribute) and func.attr in _B5_FORBIDDEN_SYMBOLS:
                    errors.append(
                        f"[B5] {rel}:{node.lineno}: agent-runtime calls "
                        f"mission-engine write function '{func.attr}'"
                    )
            # Check Name references (e.g. class inheritance, type annotations)
            elif isinstance(node, ast.Name) and node.id in _B5_FORBIDDEN_SYMBOLS:
                errors.append(
                    f"[B5] {rel}:{node.lineno}: agent-runtime references "
                    f"mission-engine write symbol '{node.id}'"
                )
    return errors


def _load_provider_model_identifiers(root: Path) -> list[str]:
    """Return provider model identifier strings from docs/compatibility.md."""
    doc = root / COMPATIBILITY_DOC
    identifiers: list[str] = []
    if not doc.exists():
        return identifiers
    text = doc.read_text(encoding="utf-8")
    # Collect strings that look like provider model IDs: contain a "/" or "-" with version-like
    # segments, or match common Fireworks/OpenAI model naming patterns.
    # Patterns: "accounts/fireworks/models/…", "fireworks/…", "openai/…", "meta-llama/…",
    # and any quoted identifier with 2+ segments separated by "/" or "-" in the compat table.
    for m in re.finditer(
        r"""["']([a-z0-9][\w./-]{5,}(?:[-/][a-z0-9][\w./-]*)*)["']""",
        text,
    ):
        candidate = m.group(1)
        # Only model-identifier-shaped strings: contains "/" or at least two "-" groups
        if "/" in candidate or candidate.count("-") >= 2:
            identifiers.append(candidate)
    # Also pick up bare identifiers in the table (not quoted) that look like model names
    for m in re.finditer(
        r"(?:fireworks|openai|meta-llama|accounts/fireworks/models)/[\w./-]+", text
    ):
        identifiers.append(m.group(0))
    return list(dict.fromkeys(identifiers))  # deduplicate, preserve order


# Known provider model identifier patterns (R17.12).
_PROVIDER_ID_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Fireworks: accounts/fireworks/models/<name>
    re.compile(r"""["']accounts/fireworks/models/[\w./-]+["']"""),
    # Fireworks short form: fireworks/<name>
    re.compile(r"""["']fireworks/[\w./-]+["']"""),
    # OpenAI-compatible: openai/<name> or gpt-* or text-davinci-* etc.
    re.compile(r"""["'](?:openai/[\w./-]+|gpt-[\w.-]+|text-davinci-[\w.-]+)["']"""),
    # Meta Llama: meta-llama/<name>
    re.compile(r"""["']meta-llama/[\w./-]+["']"""),
    # Mistral, Mixtral
    re.compile(r"""["'](?:mistralai/|mistral-|mixtral-)[\w./-]+["']"""),
)

# Files that ARE allowed to contain model identifier strings (the compat doc itself, example
# configs, scripts that check providers, and test fixtures).
_B6_ALLOWLISTED_PATHS = (
    "docs/compatibility.md",
    "config/model-profiles.example.json",
    "scripts/check_model_provider.py",
    "tests/fixtures/",
)


def check_agent_runtime_b6(root: Path) -> list[str]:
    """B6: No source file under packages/ or domains/ contains
    a provider model ID literal [R17.12].
    """
    errors: list[str] = []
    identifiers_from_doc = _load_provider_model_identifiers(root)

    scan_dirs = (root / "packages", root / "domains")
    for directory in scan_dirs:
        if not directory.is_dir():
            continue
        for path in _text_files(root, (directory,)):
            if path.suffix not in {".py", ".toml", ".json", ".yaml", ".yml"}:
                continue
            if _is_boundary_fixture(path, root):
                continue
            rel = _rel(path, root)
            if any(rel.startswith(p) for p in _B6_ALLOWLISTED_PATHS):
                continue
            text = _read_text(path)
            if text is None:
                continue
            # Check against pattern-based rules
            for pattern in _PROVIDER_ID_PATTERNS:
                m = pattern.search(text)
                if m:
                    errors.append(
                        f"[B6] {rel}: provider model identifier literal "
                        f"'{m.group(0)}' (use Model_Profile + env var)"
                    )
                    break
            else:
                # Check against identifiers found in the compatibility doc
                for ident in identifiers_from_doc:
                    if len(ident) >= 10 and ident in text:
                        errors.append(
                            f"[B6] {rel}: provider model identifier literal "
                            f"'{ident}' (use Model_Profile + env var)"
                        )
                        break
    return errors


# Only these two files within agent-runtime may reference fenced_tx_factory.
_B8_ALLOWED_RELPATHS = frozenset(
    {
        "packages/agent-runtime/agent_runtime/tools/broker.py",
        "packages/agent-runtime/agent_runtime/tools/invoker_ports.py",
        # Also allow the spec-named paths in case the layout is reorganised.
        "packages/agent-runtime/zogo_agent_runtime/tools/broker.py",
        "packages/agent-runtime/zogo_agent_runtime/tools/invoker_ports.py",
    }
)


def check_agent_runtime_b8(root: Path) -> list[str]:
    """B8: Only broker.py and invoker_ports.py reference fenced_tx_factory [R7.14]."""
    errors: list[str] = []
    agent_runtime_dir = root / "packages" / "agent-runtime"
    if not agent_runtime_dir.is_dir():
        return errors
    for path in _py_files(agent_runtime_dir):
        if _is_boundary_fixture(path, root):
            continue
        rel = _rel(path, root)
        if rel in _B8_ALLOWED_RELPATHS:
            continue
        text = _read_text(path)
        if text is None:
            continue
        if "fenced_tx_factory" in text:
            errors.append(
                f"[B8] {rel}: fenced_tx_factory reference outside "
                "tools/broker.py and tools/invoker_ports.py"
            )
    return errors


def check_agent_runtime_boundaries(root: Path) -> list[str]:
    """B1–B6, B8: enforce all agent-runtime import and content boundaries."""
    errors: list[str] = []
    for check in (
        check_agent_runtime_b1,
        check_agent_runtime_b2,
        check_agent_runtime_b3,
        check_agent_runtime_b4,
        check_agent_runtime_b5,
        check_agent_runtime_b6,
        check_agent_runtime_b8,
    ):
        errors += check(root)
    return errors


def check_strands_tools_dependency(root: Path) -> list[str]:
    errors: list[str] = []
    for path in _iter_files(root, "pyproject.toml"):
        try:
            tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            continue
        if "strands-agents-tools" in path.read_text(encoding="utf-8").lower():
            errors.append(f"{_rel(path, root)}: prohibited dependency 'strands-agents-tools'")
    return errors


def check_strands_version(root: Path) -> list[str]:
    doc = root / COMPATIBILITY_DOC
    if not doc.exists():
        return []
    text = doc.read_text(encoding="utf-8")
    match = re.search(r"strands-agents[^0-9]*([0-9]+\.[0-9]+\.[0-9]+)", text, re.IGNORECASE)
    if not match:
        return []
    recorded = match.group(1)
    mismatches: list[str] = []
    for path in _iter_files(root, "pyproject.toml"):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            continue
        for req in _py_requirements(data):
            if req.lower().startswith("strands-agents=="):
                pinned = req.split("==", 1)[1].strip()
                if pinned != recorded:
                    mismatches.append(
                        f"{_rel(path, root)}: installed Strands Agents '{pinned}' "
                        f"differs from recorded '{recorded}'"
                    )
    return mismatches


def check_runtime_environment_template(root: Path) -> list[str]:
    template = root / ".env.example"
    if not template.exists():
        return []
    entries = set(
        re.findall(r"^([A-Z][A-Z0-9_]*)=", template.read_text(encoding="utf-8"), re.MULTILINE)
    )
    required = {
        "ZOGO_AGENT_MAX_REPAIR_ATTEMPTS",
        "ZOGO_AGENT_MAX_DELEGATION_DEPTH",
        "ZOGO_AGENT_MAX_DELEGATED_CALLS",
        "ZOGO_AGENT_MAX_DENIED_TOOL_CALLS",
        "ZOGO_AGENT_MAX_INPUT_BYTES",
        "ZOGO_AGENT_MAX_UNTRUSTED_BYTES",
        "ZOGO_AGENT_MAX_OUTPUT_BYTES",
        "ZOGO_TOOL_TIMEOUT_SECONDS",
        "ZOGO_TOOL_MAX_OUTPUT_BYTES",
        "ZOGO_MODEL_PROFILES_FILE",
        "ZOGO_MODEL_DEFAULT_PROFILE",
        "ZOGO_MODEL_REQUEST_TIMEOUT_SECONDS",
        "ZOGO_MODEL_RETRY_BUDGET",
        "ZOGO_MODEL_RATE_LIMIT_RPM",
        "ZOGO_MODEL_RATE_LIMIT_MAX_WAIT_SECONDS",
        "ZOGO_PROVIDER_CHECK_TTL_SECONDS",
        "ZOGO_PROVIDER_CHECK_TIMEOUT_SECONDS",
        "ZOGO_MCP_ENABLED",
        "ZOGO_MCP_SERVERS",
        "ZOGO_FIREWORKS_API_KEY",
        "ZOGO_FIREWORKS_BASE_URL",
        "ZOGO_OPENAI_COMPAT_API_KEY",
        "ZOGO_OPENAI_COMPAT_BASE_URL",
        "ZOGO_LIVE_PROVIDER_TESTS",
    }
    return [
        f".env.example: missing runtime setting '{name}'" for name in sorted(required - entries)
    ]


def check_portability_evidence(root: Path) -> list[str]:
    doc = root / COMPATIBILITY_DOC
    if not doc.exists():
        return []
    text = doc.read_text(encoding="utf-8")
    if "Portability_Claim_Level: `live_level`" not in text:
        return []
    evidence = root / "docs/evidence/model-gateway-live.json"
    if not evidence.exists():
        return ["live_level: docs/evidence/model-gateway-live.json is missing"]
    try:
        data = json.loads(evidence.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ["live_level: docs/evidence/model-gateway-live.json is invalid"]
    providers = data if isinstance(data, list) else data.get("providers", [])
    distinct = {
        row.get("provider_id")
        for row in providers
        if isinstance(row, dict) and row.get("provider_id")
    }
    if len(distinct) < 2:
        return ["live_level: evidence for at least 2 distinct provider_id values is required"]
    return []


def _text_files(root: Path, directories: Iterable[Path]) -> Iterator[Path]:
    for directory in directories:
        if not directory.exists():
            continue
        for current, dirnames, filenames in os.walk(directory):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for filename in filenames:
                path = Path(current) / filename
                if path.is_file():
                    yield path


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _allowlist(root: Path, name: str) -> set[str]:
    path = root / "scripts" / name
    text = _read_text(path)
    if text is None:
        return set()
    return {
        line.strip().replace("\\", "/")
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


def _import_names(tree: ast.AST) -> Iterator[tuple[str, int]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module, node.lineno


_HOME_EXPECTED_TOOL_NAMES = frozenset(
    {
        "home_incident_get",
        "home_readings_collect",
        "home_sensors_get_status",
        "home_devices_list_capabilities",
        "home_containment_precheck",
        "home_readback_collect",
        "home_valve_close",
    }
)
_HOME_TOOL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_HOME_TOOL_CATALOG = "domains/home/zogo_home/tool_catalog.json"
_HOME_ALLOWED_SENSITIVITIES = frozenset({"read", "device_actuation"})
_HOME_DB_SCHEMA = "app_home"
_HOME_BANNED_ACTUATION_WORDS = (
    "reopen",
    "re_open",
    "notify",
    "notification",
    "emergency",
    "sms",
    "dial",
)
_HOME_IDENTIFIER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(app_home|home_incident|home_reading|water_leak|gas_leel"
    r"|shutoff_valve|close_valve|simulated_valve)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_HOME_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# A telephone number of 7 or more digits (Requirement 2 criterion 3). Digit runs that
# sit inside a hexadecimal token (UUIDs, checksums of the deterministic simulator) are
# structural data, not telephone numbers.
_HOME_TELEPHONE_PATTERN = re.compile(r"(?<![0-9a-fA-F])\d{7,}(?![0-9a-fA-F])")


def _home_tree(root: Path) -> Path | None:
    home = root / "domains" / "home"
    return home if home.is_dir() else None


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return None


def _py_files(directory: Path) -> Iterator[Path]:
    for current, dirnames, filenames in os.walk(directory):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                yield Path(current) / filename


def check_home_h1(root: Path) -> list[str]:
    """H1: no platform file imports the Home domain (R1.2, no exception)."""
    errors: list[str] = []
    for directory in (root / "packages", root / "workers", root / "services" / "api"):
        if not directory.is_dir():
            continue
        for path in _py_files(directory):
            tree = _parse(path)
            if tree is None:
                continue
            for module, line in _import_names(tree):
                if module == "domains.home" or module.startswith("domains.home."):
                    errors.append(
                        f"[H1] {_rel(path, root)}:{line}: forbidden Home import "
                        f"'{module}' (Home loads only through its zogo.apps entry point; "
                        "no exception, including services/api/app_modules.py)"
                    )
                elif module == "zogo_home" or module.startswith("zogo_home."):
                    errors.append(
                        f"[H1] {_rel(path, root)}:{line}: forbidden Home package import '{module}'"
                    )
    return errors


def check_home_h2(root: Path) -> list[str]:
    """H2: no Home identifier in core Python except the allowlisted migration (R1.3)."""
    errors: list[str] = []
    allowlist = _allowlist(root, "home_core_allowlist.txt")
    for item in allowlist:
        if not (item.startswith("migrations/versions/") and item.endswith(".py")):
            errors.append(
                f"[H2] scripts/home_core_allowlist.txt: invalid path '{item}' "
                "(at most the migration file may be listed)"
            )
    for directory in (root / "packages", root / "workers"):
        if not directory.is_dir():
            continue
        for path in _py_files(directory):
            rel = _rel(path, root)
            if rel in allowlist:
                continue
            text = _read_text(path)
            if text is None:
                continue
            match = _HOME_IDENTIFIER_PATTERN.search(text)
            if match:
                errors.append(
                    f"[H2] {rel}: Home-only identifier '{match.group(1)}' in core code "
                    "(core files may not name Home tables or entities)"
                )
    return errors


def check_home_h3(root: Path) -> list[str]:
    """H3: forbidden imports inside domains/home/ and the Home frontend (R1.4)."""
    home = _home_tree(root)
    if home is None:
        return []
    forbidden = (
        "domains.cloud",
        "strands",
        "strands_tools",
        "model_gateway.providers",
        "subprocess",
    )
    errors: list[str] = []
    for path in _text_files(root, (home,)):
        if path.suffix != ".py":
            continue
        tree = _parse(path)
        if tree is None:
            continue
        for module, line in _import_names(tree):
            if any(module == item or module.startswith(item + ".") for item in forbidden):
                errors.append(f"[H3] {_rel(path, root)}:{line}: forbidden Home import '{module}'")
    frontend = root / "apps" / "home-web"
    for path in _text_files(root, (frontend,)):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
            continue
        text = _read_text(path)
        if text and re.search(r"""(?:from\s*|require\s*\()\s*["'][^"']*cloud-web""", text):
            errors.append(f"[H3] {_rel(path, root)}: Home frontend imports the Cloud frontend")
    return errors


def check_home_h4(root: Path) -> list[str]:
    """H4: no ambient clock or randomness under domains/home/ outside clock.py and prng.py."""
    home = _home_tree(root)
    if home is None:
        return []
    ambient_calls = {
        "datetime.now",
        "datetime.utcnow",
        "time.time",
        "time.sleep",
        "random.random",
        "random.seed",
    }
    exempt = {
        "domains/home/zogo_home/clock.py",
        "domains/home/zogo_home/prng.py",
    }
    errors: list[str] = []
    for path in _text_files(root, (home,)):
        if path.suffix != ".py":
            continue
        rel = _rel(path, root)
        if rel in exempt:
            continue
        tree = _parse(path)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                name = f"{node.value.id}.{node.attr}"
                if name in ambient_calls:
                    errors.append(
                        f"[H4] {rel}:{node.lineno}: prohibited ambient call '{name}' "
                        "(all Home time and randomness is injected through clock.py or prng.py)"
                    )
    return errors


def check_home_h5(root: Path) -> list[str]:
    """H5: no eval, exec, importlib.import_module or __import__ under domains/home/ (R1.10)."""
    home = _home_tree(root)
    if home is None:
        return []
    errors: list[str] = []
    for path in _text_files(root, (home,)):
        if path.suffix != ".py":
            continue
        tree = _parse(path)
        if tree is None:
            continue
        rel = _rel(path, root)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec", "__import__"}:
                errors.append(f"[H5] {rel}:{node.lineno}: prohibited dynamic call '{node.func.id}'")
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "importlib"
            ):
                errors.append(
                    f"[H5] {rel}:{node.lineno}: prohibited dynamic call 'importlib.import_module'"
                )
    return errors


def _home_catalog(root: Path) -> list[dict[str, object]] | None:
    path = root / _HOME_TOOL_CATALOG
    text = _read_text(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    tools = data.get("tools") if isinstance(data, dict) else None
    return tools if isinstance(tools, list) else None


def check_home_h6(root: Path) -> list[str]:
    """H6: Tool catalog sensitivities, write flags and the Tool name pattern (R1.8, R1.9)."""
    home = _home_tree(root)
    if home is None:
        return []
    catalog = _home_catalog(root)
    if catalog is None:
        return [f"[H6] {_HOME_TOOL_CATALOG}: missing or invalid Home Tool catalog"]
    errors: list[str] = []
    seen: set[str] = set()
    for item in catalog:
        if not isinstance(item, dict):
            errors.append(f"[H6] {_HOME_TOOL_CATALOG}: non-object Tool entry")
            continue
        name = str(item.get("name", ""))
        sensitivity = str(item.get("sensitivity", ""))
        idempotent = item.get("idempotent_safe")
        approval = item.get("approval_mandatory")
        db_writing = item.get("db_writing")
        db_schema = item.get("db_writing_schema")
        if name in seen:
            errors.append(f"[H6] {_HOME_TOOL_CATALOG}: duplicate Tool name '{name}'")
        seen.add(name)
        if not _HOME_TOOL_NAME_PATTERN.fullmatch(name):
            errors.append(
                f"[H6] {_HOME_TOOL_CATALOG}: Tool name '{name}' violates ^[a-zA-Z0-9_-]{{1,64}}$"
            )
        if sensitivity not in _HOME_ALLOWED_SENSITIVITIES:
            errors.append(
                f"[H6] {_HOME_TOOL_CATALOG}: Tool '{name}' has forbidden Sensitivity "
                f"'{sensitivity}' (only 'read' and 'device_actuation' are permitted)"
            )
        if name == "home_valve_close":
            if sensitivity != "device_actuation" or idempotent is not False:
                errors.append(
                    f"[H6] {_HOME_TOOL_CATALOG}: home_valve_close must be 'device_actuation' "
                    "and idempotent_safe false"
                )
            if approval is not True:
                errors.append(
                    f"[H6] {_HOME_TOOL_CATALOG}: home_valve_close must be approval_mandatory"
                )
            if db_writing is not True or db_schema != _HOME_DB_SCHEMA:
                errors.append(
                    f"[H6] {_HOME_TOOL_CATALOG}: home_valve_close must declare db_writing "
                    f"'{_HOME_DB_SCHEMA}'"
                )
        else:
            if sensitivity != "read" or idempotent is not True or approval is not False:
                errors.append(
                    f"[H6] {_HOME_TOOL_CATALOG}: read Tool '{name}' must be Sensitivity "
                    "'read', idempotent_safe true and approval_mandatory false"
                )
            expected_writing = name == "home_readback_collect"
            if db_writing is not expected_writing or (
                expected_writing and db_schema != _HOME_DB_SCHEMA
            ):
                errors.append(
                    f"[H6] {_HOME_TOOL_CATALOG}: only home_readback_collect may declare "
                    f"db_writing '{_HOME_DB_SCHEMA}' among read Tools"
                )
    return errors


def check_home_h7(root: Path) -> list[str]:
    """H7: Home route modules import no database session or engine (R17.5)."""
    home = _home_tree(root)
    if home is None:
        return []
    package = home / "zogo_home"
    route_files = (
        [path for path in (package / "routes").glob("*.py")]
        if (package / "routes").is_dir()
        else []
    )
    flat_routes = package / "routes.py"
    if flat_routes.is_file():
        route_files.append(flat_routes)
    forbidden_names = {
        "Session",
        "AsyncSession",
        "Engine",
        "AsyncEngine",
        "create_engine",
        "get_db_session",
        "get_session",
        "scoped_transaction",
    }
    errors: list[str] = []
    for path in route_files:
        tree = _parse(path)
        if tree is None:
            continue
        for module, line in _import_names(tree):
            if (
                module == "sqlalchemy"
                or module.startswith("sqlalchemy.")
                or module.startswith("platform_core.db")
            ):
                errors.append(
                    f"[H7] {_rel(path, root)}:{line}: route imports database infrastructure "
                    f"'{module}'"
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_names:
                errors.append(
                    f"[H7] {_rel(path, root)}:{node.lineno}: route references database session "
                    f"or engine '{node.id}'"
                )
    return errors


def check_home_h8(root: Path) -> list[str]:
    """H8: the Tool set is exactly the seven Tools and no actuation route exists (R15.13)."""
    home = _home_tree(root)
    if home is None:
        return []
    catalog = _home_catalog(root)
    if catalog is None:
        return [f"[H8] {_HOME_TOOL_CATALOG}: missing or invalid Home Tool catalog"]
    errors: list[str] = []
    names = {str(item.get("name", "")) for item in catalog if isinstance(item, dict)}
    missing = sorted(_HOME_EXPECTED_TOOL_NAMES - names)
    extra = sorted(names - _HOME_EXPECTED_TOOL_NAMES)
    for name in missing:
        errors.append(f"[H8] {_HOME_TOOL_CATALOG}: required Home Tool '{name}' is missing")
    for name in extra:
        errors.append(f"[H8] {_HOME_TOOL_CATALOG}: unexpected Home Tool '{name}'")
    for name in sorted(names):
        if any(word in name.lower() for word in _HOME_BANNED_ACTUATION_WORDS):
            errors.append(
                f"[H8] {_HOME_TOOL_CATALOG}: Tool '{name}' names a forbidden action "
                "(no valve reopening, device actuation, notification or emergency contact)"
            )
    route_decorator = re.compile(r"@[\w.]+\.(?:get|post|patch|put|delete)\s*\(\s*[\"']([^\"']+)")
    for path in _text_files(root, (home,)):
        if path.suffix != ".py":
            continue
        text = _read_text(path)
        if text is None:
            continue
        for match in route_decorator.finditer(text):
            route = match.group(1).lower()
            if any(word in route for word in _HOME_BANNED_ACTUATION_WORDS):
                errors.append(
                    f"[H8] {_rel(path, root)}: route '{match.group(1)}' declares a forbidden "
                    "action (no reopening, notification or emergency contact route)"
                )
    return errors


def check_home_h9(root: Path) -> list[str]:
    """H9: gate document, README disclaimer and synthetic-only fixtures (R2.10, R11.3, R21.10)."""
    home = _home_tree(root)
    if home is None:
        return []
    errors: list[str] = []
    gate = root / "docs" / "HOME-REAL-DEVICE-GATE.md"
    if not gate.is_file():
        errors.append("[H9] docs/HOME-REAL-DEVICE-GATE.md: missing Home real-device gate")
    readme = root / "README.md"
    if not readme.is_file() or "ZOGO Home is a demonstration." not in (_read_text(readme) or ""):
        errors.append("[H9] README.md: missing ZOGO Home Disclaimer_Text")
    for directory in (root / "tests" / "fixtures" / "home", home / "scenarios"):
        if not directory.is_dir():
            continue
        for path in _text_files(root, (directory,)):
            if path.suffix not in {".json", ".md", ".txt", ".yaml", ".yml"}:
                continue
            text = _read_text(path)
            if text is None:
                continue
            rel = _rel(path, root)
            email = _HOME_EMAIL_PATTERN.search(text)
            if email:
                errors.append(
                    f"[H9] {rel}: fixture contains an email address "
                    f"('{email.group(0)[:3]}***'); use synthetic identities"
                )
            phone = _HOME_TELEPHONE_PATTERN.search(text)
            if phone:
                errors.append(
                    f"[H9] {rel}: fixture contains a telephone number "
                    f"('{phone.group(0)}'); use synthetic identities"
                )
    return errors


def check_home_h10(root: Path) -> list[str]:
    """H10: no banned Home claim in docs/ or the built Home web bundle (R5.17, R19.18)."""
    home = _home_tree(root)
    if home is None:
        return []
    patterns: list[re.Pattern[str]] = []
    catalog = home / "zogo_home" / "banned_phrases.json"
    text = _read_text(catalog)
    if text is not None:
        try:
            patterns = [re.compile(item, re.IGNORECASE) for item in json.loads(text)]
        except (json.JSONDecodeError, re.error, TypeError):
            patterns = []
    if not patterns:
        patterns = [
            re.compile(item, re.IGNORECASE)
            for item in (
                r"(really|physically|actually)\s+(closed|shut)",
                r"prevent(ed|s)?\s+(a\s+|the\s+)?(flood|fire|explosion|damage|injury)",
                r"protect(ed|s)?\s+(your|the)\s+(home|family|household)",
                r"guarantee(s|d)?",
                r"(no|zero)\s+risk",
                r"100\s?%",
                r"(fully|completely)\s+safe",
            )
        ]
    exempt_constants = (
        "ZOGO Home is a demonstration.",
        "SIMULATED: this household",
    )
    errors: list[str] = []
    for path in _text_files(root, (root / "docs", root / "apps" / "home-web" / "dist")):
        rel = _rel(path, root)
        if rel == "docs/claims/banned-phrases.json":
            continue
        body = _read_text(path)
        if body is None:
            continue
        for line in body.splitlines():
            if any(line.startswith(constant) for constant in exempt_constants):
                continue
            for pattern in patterns:
                if "guarantee" in pattern.pattern and "does not guarantee" in line.lower():
                    continue
                # The bare "100%" pattern is a claim only next to a claim word; a CSS
                # width or a coverage figure is not an overclaiming phrase.
                if pattern.pattern.strip() == "100 ?%" and not re.search(
                    r"100\s?%\s*(?:safe|secure|accurate|protected|certain|reliable|guaranteed)",
                    line,
                    re.IGNORECASE,
                ):
                    continue
                if pattern.search(line):
                    errors.append(f"[H10] {rel}: banned Home claim pattern '{pattern.pattern}'")
                    break
            else:
                continue
            break
    return errors


def check_home_boundaries(root: Path) -> list[str]:
    """H1-H10: enforce simulator-only ZOGO Home boundaries."""
    errors: list[str] = []
    for check in (
        check_home_h1,
        check_home_h2,
        check_home_h3,
        check_home_h4,
        check_home_h5,
        check_home_h6,
        check_home_h7,
        check_home_h8,
        check_home_h9,
        check_home_h10,
    ):
        errors += check(root)
    return errors


def check_cloud_boundaries(root: Path) -> list[str]:
    """Enforce Cloud/core import, provider, and documentation boundaries."""
    cloud_dir = root / "domains" / "cloud"
    if not cloud_dir.exists():
        return []

    errors: list[str] = []
    core_dirs = (root / "packages", root / "workers", root / "services" / "api")
    for path in _text_files(root, core_dirs):
        text = _read_text(path)
        if text is None:
            continue
        for name in ("domains.cloud", "zogo_cloud"):
            if name in text:
                errors.append(f"{_rel(path, root)}: forbidden Cloud reference '{name}'")

    core_terms = (
        "pull_request_target",
        "pip_audit",
        "npm_audit",
        "sarif",
        "attack_path",
        "cloud_repository",
        "app_cloud",
    )
    core_allowlist = _allowlist(root, "cloud_core_allowlist.txt")
    for path in _text_files(root, (root / "packages", root / "workers")):
        rel = _rel(path, root)
        if rel in core_allowlist:
            continue
        text = _read_text(path)
        if text is None:
            continue
        for term in core_terms:
            term_pattern = rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"
            if re.search(term_pattern, text, re.IGNORECASE):
                errors.append(f"{rel}: Cloud-only identifier '{term}' in core code")
                break

    forbidden_imports = (
        "domains.home",
        "strands",
        "strands_tools",
        "model_gateway.providers",
        "subprocess",
    )
    for path in _text_files(root, (cloud_dir,)):
        if path.suffix != ".py":
            continue
        text = _read_text(path)
        if text is None:
            continue
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError as exc:
            errors.append(f"{_rel(path, root)}:{exc.lineno}: invalid Python syntax")
            continue
        for module, line in _import_names(tree):
            if any(module == item or module.startswith(item + ".") for item in forbidden_imports):
                errors.append(f"{_rel(path, root)}:{line}: forbidden Cloud import '{module}'")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if isinstance(function, ast.Name) and function.id in {"eval", "exec", "__import__"}:
                errors.append(
                    f"{_rel(path, root)}:{node.lineno}: prohibited dynamic call '{function.id}'"
                )
            elif (
                isinstance(function, ast.Attribute)
                and function.attr == "import_module"
                and isinstance(function.value, ast.Name)
                and function.value.id == "importlib"
            ):
                errors.append(
                    f"{_rel(path, root)}:{node.lineno}: prohibited dynamic call "
                    "'importlib.import_module'"
                )

    frontend = root / "apps" / "cloud-web"
    for path in _text_files(root, (frontend,)):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        text = _read_text(path)
        if text and re.search(r"""(?:from\s*|require\s*\()\s*["']apps/home-web(?:/|["'])""", text):
            errors.append(f"{_rel(path, root)}: Cloud frontend imports Home frontend")

    allowed_method_files = {
        "domains/cloud/zogo_cloud/providers/github_issue_writer.py",
        "domains/cloud/zogo_cloud/providers/local_fixture.py",
    }
    method_pattern = re.compile(
        r"\b(?:POST|PATCH|PUT|DELETE|OPTIONS|TRACE|CONNECT)\b|"
        r"(?i:\.(?:post|patch|put|delete|options|trace|connect)\s*\()"
    )
    route_decorator = re.compile(r"(?m)^\s*@[\w.]+\.(?:post|patch|put|delete)\s*\([^\n]*\)")
    for path in _text_files(root, (cloud_dir,)):
        if path.suffix != ".py" or _rel(path, root) in allowed_method_files:
            continue
        text = _read_text(path)
        if text is None:
            continue
        checked = route_decorator.sub("", text)
        if method_pattern.search(checked):
            errors.append(f"{_rel(path, root)}: non-read-only HTTP method reference")

    routes_dir = cloud_dir / "zogo_cloud" / "routes"
    route_files = list(_text_files(root, (routes_dir,)))
    flat_routes = cloud_dir / "zogo_cloud" / "routes.py"
    if flat_routes.is_file():
        route_files.append(flat_routes)
    forbidden_db_names = {
        "Session",
        "AsyncSession",
        "Engine",
        "AsyncEngine",
        "create_engine",
        "get_db_session",
        "get_session",
        "scoped_transaction",
    }
    for path in route_files:
        if path.suffix != ".py":
            continue
        text = _read_text(path)
        if text is None:
            continue
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError:
            continue
        for module, line in _import_names(tree):
            if (
                module == "sqlalchemy"
                or module.startswith("sqlalchemy.")
                or module.startswith("platform_core.db")
            ):
                errors.append(
                    f"{_rel(path, root)}:{line}: route imports database infrastructure '{module}'"
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_db_names:
                errors.append(
                    f"{_rel(path, root)}:{node.lineno}: route references database session or "
                    f"engine '{node.id}'"
                )

    pyproject_path = cloud_dir / "pyproject.toml"
    if pyproject_path.exists():
        try:
            project = tomllib.loads(pyproject_path.read_text(encoding="utf-8")).get("project", {})
            entry_points = project.get("entry-points", {})
        except (OSError, tomllib.TOMLDecodeError):
            entry_points = {}
        expected = {"zogo.apps": {"cloud": "zogo_cloud.app:get_app"}}
        if entry_points != expected:
            errors.append(
                "domains/cloud/pyproject.toml: expected exactly the zogo.apps entry "
                'cloud = "zogo_cloud.app:get_app"'
            )

    core_allowlist_path = root / "scripts" / "cloud_core_allowlist.txt"
    core_allowlist_text = _read_text(core_allowlist_path)
    if core_allowlist_text is None:
        errors.append("scripts/cloud_core_allowlist.txt: missing Cloud core allowlist")
    else:
        for item in _allowlist(root, "cloud_core_allowlist.txt"):
            if not item.startswith("migrations/") or not item.endswith(".py"):
                errors.append(f"scripts/cloud_core_allowlist.txt: invalid path '{item}'")

    fenced_allowlist_path = root / "scripts" / "cloud_fenced_tx_allowlist.txt"
    if _read_text(fenced_allowlist_path) is None:
        errors.append("scripts/cloud_fenced_tx_allowlist.txt: missing fenced transaction allowlist")
    fenced_allowlist = _allowlist(root, "cloud_fenced_tx_allowlist.txt")
    for item in fenced_allowlist:
        if not item.startswith("domains/cloud/zogo_cloud/repositories/") or not item.endswith(
            ".py"
        ):
            errors.append(f"scripts/cloud_fenced_tx_allowlist.txt: invalid path '{item}'")
    fenced_files = {
        _rel(path, root)
        for path in _text_files(root, (cloud_dir,))
        if (text := _read_text(path)) is not None and "fenced_tx_factory" in text
    }
    for item in sorted(fenced_files - fenced_allowlist):
        errors.append(f"{item}: fenced_tx_factory outside repository allowlist")
    for item in sorted(fenced_allowlist - fenced_files):
        errors.append(
            f"scripts/cloud_fenced_tx_allowlist.txt: no fenced_tx_factory reference in '{item}'"
        )

    forbidden_sensitivities = (
        "destructive",
        "security_control",
        "production_change",
        "device_actuation",
    )
    forbidden_operations = (
        "pull_request",
        "merge",
        "rollback",
        "permission_change",
    )
    for path in _text_files(root, (cloud_dir,)):
        if path.suffix not in {".py", ".md", ".yaml", ".yml"}:
            continue
        text = _read_text(path)
        if text is None:
            continue
        rel = _rel(path, root)
        for sensitivity in forbidden_sensitivities:
            if re.search(rf"(?<![A-Za-z0-9_]){sensitivity}(?![A-Za-z0-9_])", text, re.IGNORECASE):
                errors.append(f"{rel}: forbidden Cloud sensitivity '{sensitivity}'")
        for operation in forbidden_operations:
            if re.search(rf"(?<![A-Za-z0-9_]){operation}(?![A-Za-z0-9_])", text, re.IGNORECASE):
                errors.append(f"{rel}: forbidden Cloud operation '{operation}'")

    banned_patterns = (
        r"will be (?:breached|hacked|compromised|exploited)",
        r"guarantee(?:s|d)?",
        r"(?:certain|certainly|certainty).{0,40}(?:breach|attack|compromise)",
        r"100 ?% ?(?:secure|safe|protected|accurate)",
        r"(?:no|zero)\s+risk\s+(?:of|to|from|in|involved|whatsoever|remains)",
        r"cannot be (?:breached|hacked|exploited)",
        r"predicts? (?:that )?a breach",
        r"inevitable",
        r"(?:definitely|certainly) will",
    )
    docs_files = list(_text_files(root, (root / "docs",)))
    readme = root / "README.md"
    if readme.is_file():
        docs_files.append(readme)
    bundle = root / "apps" / "cloud-web" / "dist"
    docs_files.extend(_text_files(root, (bundle,)))
    for path in docs_files:
        if _rel(path, root) == "docs/claims/banned-phrases.json":
            continue
        text = _read_text(path)
        if text is None:
            continue
        for phrase in ("runs scanners", "built-in scanner", "scanner integration"):
            if phrase in text.lower():
                errors.append(f"{_rel(path, root)}: banned Cloud phrase '{phrase}'")
        for pattern in banned_patterns:
            if "guarantee" in pattern and "does not guarantee" in text.lower():
                continue
            # "predicts a breach" is banned only as a claim; the honest negation
            # ("does not predict that a breach will happen") must pass.
            if "predict" in pattern and "not predict" in text.lower():
                continue
            if re.search(pattern, text, re.IGNORECASE):
                errors.append(f"{_rel(path, root)}: banned Cloud claim pattern '{pattern}'")
                break
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if (
                re.search(
                    r"\b(?:prediction|predictive|forecast|scoring)\b",
                    sentence,
                    re.IGNORECASE,
                )
                and re.search(r"\bvalidated\b", sentence, re.IGNORECASE)
                and "docs/evidence/cloud-evaluation.json" not in sentence
                and "docs/evidence/cloud-evaluation.json" not in text
            ):
                errors.append(
                    f"{_rel(path, root)}: validation claim lacks Cloud evaluation evidence"
                )
                break
    return errors


def check_reuse_spec_upkeep(root: Path) -> list[str]:
    spec = root / ".kiro/specs/reuse-validation"
    missing = [
        name for name in ("requirements.md", "design.md", "tasks.md") if not (spec / name).is_file()
    ]
    if missing:
        return [f"{spec.relative_to(root).as_posix()}: missing " + ", ".join(missing)]
    errors: list[str] = []
    task_evidence = root / "docs/evidence/task-evidence.json"
    recorded: set[str] = set()
    if task_evidence.is_file():
        try:
            data = json.loads(task_evidence.read_text(encoding="utf-8"))
            if isinstance(data, list):
                recorded.update(str(item) for item in data)
            elif isinstance(data, dict):
                recorded.update(str(item) for item in data.keys())
        except json.JSONDecodeError:
            errors.append("docs/evidence/task-evidence.json: malformed JSON")
    reuse_tasks = spec / "tasks.md"
    if reuse_tasks.is_file():
        tasks = reuse_tasks
        for lineno, line in enumerate(tasks.read_text(encoding="utf-8").splitlines(), start=1):
            match = re.match(r"\s*- \[x\]\s+([0-9]+(?:\.[0-9]+)*(?:\.[0-9]+)?)", line)
            if match:
                task_id = match.group(1)
                if task_id not in recorded:
                    errors.append(
                        f"{tasks.relative_to(root).as_posix()}:{lineno}: task {task_id} is marked "
                        "done without recorded evidence"
                    )
    return errors


def validate(root: Path) -> list[str]:
    errors = check_structure(root)
    errors += check_reuse_spec_upkeep(root)
    errors += check_readme_container_refs(root)
    errors += check_requires_python(root)
    errors += check_pins_documented(root)
    errors += check_mission_domain_imports(root)
    errors += check_agent_runtime_boundaries(root)
    errors += check_strands_version(root)
    errors += check_runtime_environment_template(root)
    errors += check_portability_evidence(root)
    errors += check_home_boundaries(root)
    errors += check_cloud_boundaries(root)
    return errors


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fast", action="store_true")
    parser.parse_args(argv)

    errors = validate(root)
    if errors:
        print("\n".join(errors))
        return 1
    print("ZOGO workspace structure, hook JSON, README, Python version and pin checks validated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
