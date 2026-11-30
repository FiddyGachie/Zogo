from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.scaffold.render import APP_ID_RE, render_template


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if not APP_ID_RE.fullmatch(args.app_id):
        print("INVALID_APP_ID")
        return 2
    target = Path(args.out)
    if target.exists() and any(target.iterdir()):
        print("TARGET_NOT_EMPTY")
        return 2
    template = ROOT / "domains/_template"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        temp_out = Path(temp) / "app"
        temp_out.mkdir()
        rendered = render_template(template, temp_out, args.app_id, args.title)
        for path in rendered:
            text = path.read_text(encoding="utf-8")
            if "{{" in text:
                print("TEMPLATE_RENDER_ERROR")
                return 2
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(temp_out), str(target))
    print(f"SCAFFOLD_OK {args.app_id} {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
