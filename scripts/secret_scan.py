"""Shared secret scanner for pre-commit, CI (PR diff and working tree) and the bundle scan.

One rule set (``detect-secrets`` plugins configured in ``.secret-scanner.json``) is used by every
entry point (R2.2, R15.5, R15.6). Secret values are never printed: findings are reported as
``path:line: <detector type>`` only. Real env files (``.env``, ``.env.*`` other than the committed
``*.example`` templates) are never read, even when passed explicitly.

Usage::

    uv run python scripts/secret_scan.py [PATH ...]    # files or directories; default: whole tree
    uv run python scripts/secret_scan.py apps/zogo-cloud/web/dist apps/zogo-home/web/dist
    (bundle scan)

Exit code 0 when there are no findings, 1 when there is at least one, 2 on usage errors.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from detect_secrets.core import scan
from detect_secrets.settings import transient_settings

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / ".secret-scanner.json"

SKIPPED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "node_modules",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".hypothesis",
        "__pycache__",
    }
)
MAX_FILE_BYTES = 5_000_000


@dataclass(frozen=True)
class Finding:
    """A scanner hit. Deliberately carries no secret value."""

    path: str
    line: int
    kind: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}"


def is_real_env_file(path: Path) -> bool:
    """True for ``.env`` and ``.env.*`` files that are not committed ``*.example`` templates."""
    name = path.name
    if name.endswith(".example"):
        return False
    return name == ".env" or name.startswith(".env.")


def load_config(config_path: Path = CONFIG_PATH) -> dict[str, object]:
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{config_path} must contain a JSON object")
    return data


def placeholder_values(config: dict[str, object]) -> frozenset[str]:
    raw = config.get("placeholder_values", [])
    if not isinstance(raw, list):
        raise ValueError("placeholder_values must be a list")
    return frozenset(str(item).lower() for item in raw)


def iter_files(paths: Iterable[Path]) -> Iterator[Path]:
    for path in paths:
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if SKIPPED_DIRS.intersection(child.relative_to(path).parts):
                    continue
                if child.is_file():
                    yield child
        elif path.is_file():
            yield path


def scan_files(paths: Iterable[Path], config_path: Path = CONFIG_PATH) -> list[Finding]:
    """Scan ``paths`` (files or directories) and return findings without secret values."""
    config = load_config(config_path)
    placeholders = placeholder_values(config)
    allowlist = load_path_allowlist(config)
    settings = {
        "plugins_used": config["plugins_used"],
        "filters_used": config.get("filters_used", []),
    }
    findings: list[Finding] = []
    with transient_settings(settings):
        for file in iter_files(paths):
            if is_real_env_file(file) or file.stat().st_size > MAX_FILE_BYTES:
                continue
            try:
                shown = file.resolve().relative_to(ROOT).as_posix()
            except ValueError:
                shown = file.as_posix()
            for secret in scan.scan_file(str(file)):
                value = (secret.secret_value or "").lower()
                if value in placeholders:
                    continue
                if secret.type in path_types(allowlist, shown):
                    continue
                findings.append(Finding(shown, secret.line_number, secret.type))
    return findings


def path_types(allowlist: dict[str, list[str]], shown: str) -> frozenset[str]:
    """Detector types allowed under path prefixes (synthetic fixtures in ``tests/``)."""
    allowed: set[str] = set()
    for prefix, types in allowlist.items():
        if shown.startswith(prefix):
            allowed.update(types)
    return frozenset(allowed)


def load_path_allowlist(config: dict[str, object]) -> dict[str, list[str]]:
    raw = config.get("path_type_allowlist", {})
    if not isinstance(raw, dict):
        raise ValueError("path_type_allowlist must be an object")
    return {str(k): [str(t) for t in v] for k, v in raw.items() if isinstance(v, list)}


def default_targets() -> list[Path]:
    return [ROOT]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    targets = [Path(arg) for arg in args] if args else default_targets()
    missing = [str(t) for t in targets if not t.exists()]
    if missing:
        print(f"secret_scan: path not found: {', '.join(missing)}", file=sys.stderr)
        return 2
    findings = scan_files(targets)
    for finding in findings:
        print(finding.render())
    if findings:
        print(f"secret_scan: {len(findings)} finding(s); values withheld", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
