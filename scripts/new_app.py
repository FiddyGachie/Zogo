from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.scaffold.render import APP_ID_RE, render_template, validate_title

# Any left-over scaffold token: {{app_id}}, {{ app_id | upper }}, {{APP_ID}}, {{AppTitle}} ...
_TOKEN_RE = re.compile(r"\{\{\s*[A-Za-z_]+(?:\s*\|\s*[a-z]+)?\s*\}\}")
_REQUIRED_MANIFEST_KEYS = ("app_id", "modules", "storage_prefix")


def check_entry_point(pyproject: Path, app_id: str) -> str | None:
    """Return an error code unless ``[project.entry-points."zogo.apps"]`` maps ``app_id``."""
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "PYPROJECT_INVALID"
    group = data.get("project", {}).get("entry-points", {}).get("zogo.apps")
    expected = f"zogo_{app_id}.app:get_app"
    if not isinstance(group, Mapping) or group.get(app_id) != expected or len(group) != 1:
        return "ENTRY_POINT_INVALID"
    return None


def check_manifest(manifest: Path, app_id: str) -> str | None:
    """Return an error code unless the manifest parses and has the required keys."""
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return "MANIFEST_INVALID"
    if not isinstance(data, Mapping):
        return "MANIFEST_INVALID"
    if any(key not in data for key in _REQUIRED_MANIFEST_KEYS):
        return "MANIFEST_INVALID"
    modules = data["modules"]
    if (
        data["app_id"] != app_id
        or data["storage_prefix"] != f"{app_id}/"
        or not isinstance(modules, list)
        or not modules
    ):
        return "MANIFEST_INVALID"
    return None


def validate_output(root: Path, rendered: list[Path], app_id: str) -> str | None:
    """Return the first failing check code for a rendered tree, or ``None`` when it is valid."""
    for path in rendered:
        if _TOKEN_RE.search(path.read_text(encoding="utf-8")) or "{{" in path.name:
            return "TEMPLATE_RENDER_ERROR"
    return check_entry_point(root / "pyproject.toml", app_id) or check_manifest(
        root / "manifest.yaml", app_id
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument(
        "--out",
        required=True,
        help="empty target directory; inside this repo use apps/<app-slug>/domain",
    )
    args = parser.parse_args()
    if not APP_ID_RE.fullmatch(args.app_id):
        print("INVALID_APP_ID")
        return 2
    if not validate_title(args.title):
        print("INVALID_TITLE")
        return 2
    target = Path(args.out)
    if target.exists() and any(target.iterdir()):
        print("TARGET_NOT_EMPTY")
        return 2
    template = ROOT / "skeleton/template"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        temp_out = Path(temp) / "app"
        temp_out.mkdir()
        rendered = render_template(template, temp_out, args.app_id, args.title)
        problem = validate_output(temp_out, rendered, args.app_id)
        if problem is not None:
            print(problem)
            return 2
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(temp_out), str(target))
    print(f"SCAFFOLD_OK {args.app_id} {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
