from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.exitcodes import Exit  # noqa: E402
from scripts.zogo_release.imports.pyscan import resolve_from_import  # noqa: E402
from scripts.zogo_release.imports.tsscan import extract_specifiers, resolve_relative  # noqa: E402
from scripts.zogo_release.jsonio import MalformedInput, read_json, write_json  # noqa: E402


def _relative_py_module(path: Path, repo: Path, node: ast.ImportFrom) -> str:
    if node.level:
        resolved = resolve_from_import(path, repo, node.level, node.module)
        return resolved
    return node.module or ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report")
    args = parser.parse_args()

    rule_path = ROOT / "scripts/import_boundary_rules.json"
    if not rule_path.exists():
        print("IMPORT_BOUNDARY_ERROR missing import_boundary_rules.json")
        return int(Exit.USAGE)
    try:
        rule_data = read_json(rule_path)
    except (MalformedInput, json.JSONDecodeError) as exc:
        print(f"IMPORT_BOUNDARY_ERROR malformed rules: {exc}")
        return int(Exit.USAGE)
    if not isinstance(rule_data, dict):
        print("IMPORT_BOUNDARY_ERROR malformed rules")
        return int(Exit.USAGE)

    domain_names: set[str] = set()
    for child in (ROOT / "domains").iterdir() if (ROOT / "domains").exists() else []:
        if child.is_dir():
            package_dirs = [
                entry
                for entry in child.iterdir()
                if entry.is_dir() and entry.name.startswith("zogo")
            ]
            domain_names.update({entry.name for entry in package_dirs})
            domain_names.update({f"zogo_{child.name.replace('-', '_')}"})
    forbidden_core = {"domains", "zogo_cloud", "zogo_home", "zogo_status_desk", *domain_names}

    app_names: set[str] = set()
    for package in (ROOT / "apps").glob("*/package.json") if (ROOT / "apps").exists() else []:
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
            name = data.get("name")
            if isinstance(name, str):
                app_names.add(name)
        except json.JSONDecodeError:
            return int(Exit.USAGE)

    violations: list[tuple[str, int, str, str]] = []
    parsed_files = 0
    rule_counts: dict[str, list[int]] = {
        rule_id: [0, 0] for rule_id in ("B1", "B1a", "B2", "B3", "B4", "B5", "B6", "B7", "B8")
    }

    py_roots = (
        *((ROOT / "packages").rglob("*.py") if (ROOT / "packages").exists() else []),
        *((ROOT / "services/api").rglob("*.py") if (ROOT / "services/api").exists() else []),
        *((ROOT / "workers").rglob("*.py") if (ROOT / "workers").exists() else []),
        *((ROOT / "domains").rglob("*.py") if (ROOT / "domains").exists() else []),
    )

    for path in sorted(set(py_roots)):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("domains/_template/"):
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            print(f"IMPORT_SYNTAX_ERROR {rel}:{exc.lineno or 0}")
            return int(Exit.USAGE)
        except UnicodeDecodeError:
            print(f"IMPORT_SYNTAX_ERROR {rel}:0")
            return int(Exit.USAGE)
        parsed_files += 1

        imports: list[tuple[str, int]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append((alias.name, getattr(node, "lineno", 0)))
            elif isinstance(node, ast.ImportFrom):
                module = _relative_py_module(path, ROOT, node)
                imports.append((module, getattr(node, "lineno", 0)))

        if rel.startswith(("packages/", "services/api/", "workers/")):
            rule_counts["B1"][0] += 1
            for module, line in imports:
                top = module.split(".", 1)[0]
                if top == "domains" or top in forbidden_core:
                    rule_counts["B1"][1] += 1
                    violations.append((rel, line, module, "B1"))

        if rel.startswith("domains/"):
            parts = rel.split("/")
            own_domain = parts[1] if len(parts) > 1 else ""
            own_package = f"zogo_{own_domain.replace('-', '_')}"
            rule_counts["B4"][0] += 1
            rule_counts["B8"][0] += 1
            for module, line in imports:
                top = module.split(".", 1)[0]
                if top in forbidden_core and top not in {"domains", own_package}:
                    rule_counts["B4"][1] += 1
                    violations.append((rel, line, module, "B4"))
                if (
                    top in {"strands", "strands_tools"}
                    or top == "subprocess"
                    or module.startswith("model_gateway.providers")
                ):
                    rule_counts["B8"][1] += 1
                    violations.append((rel, line, module, "B8"))

        if rel.startswith("services/api/routes/"):
            rule_counts["B6"][0] += 1
            for module, line in imports:
                if module.startswith("sqlalchemy"):
                    rule_counts["B6"][1] += 1
                    violations.append((rel, line, module, "B6"))

        if "strands_adapter" not in rel:
            rule_counts["B5"][0] += 1
            for module, line in imports:
                top = module.split(".", 1)[0]
                if top in {"strands", "strands_tools"} or module.startswith(
                    "model_gateway.providers"
                ):
                    rule_counts["B5"][1] += 1
                    violations.append((rel, line, module, "B5"))

        rule_counts["B7"][0] += 1
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ""
                if isinstance(node.func, ast.Name):
                    name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    name = node.func.attr
                if name in {"eval", "exec"}:
                    rule_counts["B7"][1] += 1
                    violations.append((rel, getattr(node, "lineno", 0), name, "B7"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in {"__import__", "importlib"}:
                rule_counts["B7"][1] += 1
                violations.append((rel, getattr(node, "lineno", 0), node.id, "B7"))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess":
                        rule_counts["B7"][1] += 1
                        violations.append((rel, getattr(node, "lineno", 0), "subprocess", "B7"))

    ts_files: list[Path] = []
    for root in (ROOT / "packages", ROOT / "apps"):
        if root.exists():
            ts_files.extend(root.rglob("*.ts"))
            ts_files.extend(root.rglob("*.tsx"))
    for path in sorted(set(ts_files)):
        rel = path.relative_to(ROOT).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            print(f"IMPORT_SYNTAX_ERROR {rel}:0")
            return int(Exit.USAGE)
        parsed_files += 1
        for spec in extract_specifiers(source):
            resolved = resolve_relative(rel, spec).replace("\\", "/")
            if rel.startswith("packages/"):
                rule_counts["B2"][0] += 1
                if "/apps/" in f"/{resolved}" or "/domains/" in f"/{resolved}":
                    rule_counts["B2"][1] += 1
                    line = 1
                    violations.append((rel, line, spec, "B2"))
            if rel.startswith("apps/"):
                rule_counts["B3"][0] += 1
                app_folder = rel.split("/")[1]
                if "/apps/" in f"/{resolved}" and f"/apps/{app_folder}/" not in f"/{resolved}/":
                    rule_counts["B3"][1] += 1
                    violations.append((rel, 1, spec, "B3"))
                if spec in app_names:
                    if spec not in {rel.split("/")[1]}:
                        rule_counts["B3"][1] += 1
                        violations.append((rel, 1, spec, "B3"))

    app_modules = ROOT / "services/api/app_modules.py"
    if app_modules.exists():
        print("NOTE composition_root_present")

    for rel, line, module, rule in sorted(set(violations)):
        print(f"IMPORT_VIOLATION {rel}:{line} {module} rule={rule}")
    for rule_id in ("B1", "B1a", "B2", "B3", "B4", "B5", "B6", "B7", "B8"):
        files, count = rule_counts[rule_id]
        print(f"RULE {rule_id} files={files} violations={count}")
    if violations:
        report = {
            "exit_code": int(Exit.FAILED),
            "tool": "check_import_boundaries",
            "violations": [
                {"path": rel, "line": line, "module": module, "rule": rule}
                for rel, line, module, rule in sorted(set(violations))
            ],
        }
    else:
        report = {"exit_code": int(Exit.OK), "tool": "check_import_boundaries", "violations": []}
        print(f"IMPORT_BOUNDARY_OK files={parsed_files}")
    if args.report:
        write_json(Path(args.report), report)
    return int(Exit.FAILED if violations else Exit.OK)


if __name__ == "__main__":
    raise SystemExit(main())
