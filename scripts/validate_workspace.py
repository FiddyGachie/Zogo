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


def check_agent_runtime_boundaries(root: Path) -> list[str]:
    errors: list[str] = []
    strands_adapter = (root / "packages/agent-runtime/agent_runtime/strands_adapter").resolve()
    forbidden_mission_dirs = (
        "packages/mission-core",
        "packages/policy",
        "packages/evidence",
        "workers",
        "services/api",
        "domains",
    )
    for path in sorted(root.rglob("*.py")):
        if SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        resolved = path.resolve()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        outside_strands = not str(resolved).startswith(str(strands_adapter))
        if outside_strands:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = {alias.name.split(".", 1)[0] for alias in node.names}
                    if "strands" in names or "strands_tools" in names:
                        errors.append(
                            f"{_rel(path, root)}: Strands import outside strands_adapter/"
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    name = node.module.split(".", 1)[0]
                    if name in {"strands", "strands_tools"}:
                        errors.append(
                            f"{_rel(path, root)}: Strands import outside strands_adapter/"
                        )
        rel = path.relative_to(root).as_posix()
        if any(
            rel == directory or rel.startswith(directory + "/")
            for directory in forbidden_mission_dirs
        ):
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(
                            "zogo_agent_runtime.strands_adapter"
                        ) or alias.name.startswith("model_gateway.providers"):
                            errors.append(
                                f"{_rel(path, root)}: forbidden runtime/provider "
                                f"import '{alias.name}'"
                            )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith(
                        "zogo_agent_runtime.strands_adapter"
                    ) or node.module.startswith("model_gateway.providers"):
                        errors.append(
                            f"{_rel(path, root)}: forbidden runtime/provider import '{node.module}'"
                        )
        if rel.startswith("packages/agent-runtime/") or rel.startswith("packages/model-gateway/"):
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in {"eval", "exec", "__import__", "importlib.import_module"}:
                        errors.append(
                            f"{_rel(path, root)}: prohibited dynamic call '{node.func.id}'"
                        )
                elif isinstance(node, ast.Import):
                    if any(alias.name == "subprocess" for alias in node.names):
                        errors.append(f"{_rel(path, root)}: prohibited import 'subprocess'")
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
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(root).parts):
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


def check_home_boundaries(root: Path) -> list[str]:
    """H1-H10: enforce simulator-only ZOGO Home boundaries."""
    errors: list[str] = []

    core_dirs = (root / "packages", root / "workers", root / "services" / "api")
    for path in _text_files(root, core_dirs):
        text = _read_text(path)
        if text and "domains.home" in text:
            errors.append(f"{_rel(path, root)}: forbidden Home import 'domains.home'")

    home_dir = root / "domains" / "home"
    allowed_home_clock_calls = {
        "datetime.now",
        "datetime.utcnow",
        "time.time",
        "time.sleep",
        "random.random",
        "random.seed",
    }
    forbidden_home_imports = (
        "domains.cloud",
        "strands",
        "strands_tools",
        "model_gateway.providers",
        "subprocess",
    )
    for path in _text_files(root, (home_dir,)):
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
            if any(
                module == item or module.startswith(item + ".") for item in forbidden_home_imports
            ):
                errors.append(f"{_rel(path, root)}:{line}: forbidden Home import '{module}'")
        rel = _rel(path, root)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in {
                    "eval",
                    "exec",
                    "__import__",
                }:
                    errors.append(f"{rel}:{node.lineno}: prohibited dynamic call '{node.func.id}'")
                if isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "importlib":
                        errors.append(
                            f"{rel}:{node.lineno}: prohibited dynamic call "
                            "'importlib.import_module'"
                        )
            if isinstance(node, ast.Attribute) and rel not in {
                "domains/home/zogo_home/clock.py",
                "domains/home/zogo_home/prng.py",
            }:
                name = ""
                if isinstance(node.value, ast.Name):
                    name = f"{node.value.id}.{node.attr}"
                if name in allowed_home_clock_calls:
                    errors.append(f"{rel}:{node.lineno}: prohibited ambient Home call '{name}'")

    routes_dir = home_dir / "zogo_home" / "routes"
    for path in _text_files(root, (routes_dir,)):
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

    if home_dir.is_dir():
        gate = root / "docs" / "HOME-REAL-DEVICE-GATE.md"
        if not gate.is_file():
            errors.append("docs/HOME-REAL-DEVICE-GATE.md: missing Home real-device gate")
        readme = root / "README.md"
        if readme.is_file():
            text = _read_text(readme) or ""
            if "ZOGO Home is a demonstration." not in text:
                errors.append("README.md: missing ZOGO Home Disclaimer_Text")

    banned_patterns = (
        r"(really|physically|actually)\s+(closed|shut)",
        r"prevent(ed|s)?\s+(a\s+|the\s+)?(flood|fire|explosion|damage|injury)",
        r"protect(ed|s)?\s+(your|the)\s+(home|family|household)",
        r"guarantee(s|d)?",
        r"(no|zero)\s+risk",
        r"100\s?%",
        r"(fully|completely)\s+safe",
    )
    for path in _text_files(root, (root / "docs", root / "apps" / "home-web" / "dist")):
        if _rel(path, root) == "docs/claims/banned-phrases.json":
            continue
        text = _read_text(path)
        if text is None:
            continue
        for pattern in banned_patterns:
            if "guarantee" in pattern and "does not guarantee" in text.lower():
                continue
            if re.search(pattern, text, re.IGNORECASE):
                errors.append(f"{_rel(path, root)}: banned Home claim pattern '{pattern}'")
                break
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
        r"(?:no|zero) risk",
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
    errors += check_strands_tools_dependency(root)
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
