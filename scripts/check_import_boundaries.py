"""Aggregate import-boundary check (rules B1 to B8 of reuse-validation design).

Exit codes: 0 no violation, 1 at least one violation, 2 unreadable rules,
unparsable source file or malformed input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.exitcodes import Exit  # noqa: E402
from scripts.zogo_release.imports.pyscan import (  # noqa: E402
    domain_package_map,
    iter_files,
    scan_python,
)
from scripts.zogo_release.imports.rules import (  # noqa: E402
    RULE_IDS,
    PySyntaxProblem,
    Violation,
    load_rules,
)
from scripts.zogo_release.imports.tsscan import extract_specifiers, resolve_relative  # noqa: E402
from scripts.zogo_release.jsonio import MalformedInput, write_json  # noqa: E402

PY_ROOTS = ("skeleton/packages", "skeleton/api", "skeleton/worker", "apps")


def _app_package_names(repo: Path) -> dict[str, str] | None:
    names: dict[str, str] = {}
    apps = repo / "apps"
    for package in sorted(apps.glob("*/web/package.json")) if apps.is_dir() else []:
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        name = data.get("name") if isinstance(data, dict) else None
        if isinstance(name, str):
            names[package.parent.parent.name] = name
    return names


def run(repo: Path, rule_file: Path) -> tuple[Exit, list[Violation], dict[str, list[int]], int]:
    """Run every rule. Returns exit code, violations, per-rule [files, violations], file count."""
    rules = load_rules(rule_file)
    domain_packages = domain_package_map(repo)
    counts: dict[str, list[int]] = {rule_id: [0, 0] for rule_id in RULE_IDS}
    violations: list[Violation] = []
    parsed = 0

    for root_name in PY_ROOTS:
        for path in iter_files(repo / root_name, (".py",)):
            rel = path.relative_to(repo).as_posix()
            if rel.startswith("skeleton/template/"):
                continue
            try:
                source = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise PySyntaxProblem(rel, 0) from exc
            found, applied = scan_python(rel, source, rules, domain_packages)
            parsed += 1
            for rule_id in applied:
                counts[rule_id][0] += 1
            violations.extend(found)

    app_names = _app_package_names(repo)
    if app_names is None:
        raise MalformedInput("apps/*/web/package.json is not valid JSON")
    ts_files = [
        *iter_files(repo / "skeleton" / "packages", (".ts", ".tsx")),
        *iter_files(repo / "apps", (".ts", ".tsx")),
    ]
    for path in ts_files:
        rel = path.relative_to(repo).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise PySyntaxProblem(rel, 0) from exc
        parsed += 1
        specs = extract_specifiers(source)
        if rules["B2"].applies_to(rel, "ts"):
            counts["B2"][0] += 1
            for spec in specs:
                resolved = f"/{resolve_relative(rel, spec)}".replace("\\", "/")
                if "/apps/" in resolved or "/domains/" in resolved:
                    violations.append(Violation(rel, 1, spec, "B2"))
        if rules["B3"].applies_to(rel, "ts"):
            counts["B3"][0] += 1
            own = rel.split("/")[1]
            for spec in specs:
                resolved = f"/{resolve_relative(rel, spec)}".replace("\\", "/")
                if "/apps/" in resolved and f"/apps/{own}/" not in f"{resolved}/":
                    violations.append(Violation(rel, 1, spec, "B3"))
                elif spec in app_names.values() and spec != app_names.get(own):
                    violations.append(Violation(rel, 1, spec, "B3"))

    if (repo / "skeleton/api/app_modules.py").exists():
        counts["B1a"][0] = 1

    violations = sorted(set(violations), key=lambda v: (v.path, v.line, v.rule, v.module))
    for violation in violations:
        counts[violation.rule][1] += 1
    return (Exit.FAILED if violations else Exit.OK), violations, counts, parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report")
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--rules", default=None)
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    rule_file = Path(args.rules) if args.rules else ROOT / "scripts/import_boundary_rules.json"

    try:
        code, violations, counts, parsed = run(repo, rule_file)
    except MalformedInput as exc:
        print(f"IMPORT_BOUNDARY_ERROR {exc}")
        return int(Exit.USAGE)
    except PySyntaxProblem as exc:
        print(f"IMPORT_SYNTAX_ERROR {exc.path}:{exc.line}")
        return int(Exit.USAGE)

    if counts["B1a"][0]:
        print("NOTE composition_root_present")
    for v in violations:
        print(f"IMPORT_VIOLATION {v.path}:{v.line} {v.module} rule={v.rule}")
    for rule_id in RULE_IDS:
        files, count = counts[rule_id]
        print(f"RULE {rule_id} files={files} violations={count}")
    if not violations and parsed > 0:
        print(f"IMPORT_BOUNDARY_OK files={parsed}")
    elif not violations:
        print("IMPORT_BOUNDARY_ERROR no source files found")
        code = Exit.USAGE
    if args.report:
        write_json(
            Path(args.report),
            {
                "schema_version": 1,
                "tool": "check_import_boundaries",
                "exit_code": int(code),
                "checks": [
                    {"id": rid, "result": "failed" if counts[rid][1] else "passed"}
                    for rid in RULE_IDS
                ],
                "violations": [
                    {"path": v.path, "line": v.line, "module": v.module, "rule": v.rule}
                    for v in violations
                ],
            },
        )
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
