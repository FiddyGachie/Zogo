from __future__ import annotations

import re
import shutil
from pathlib import Path


APP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")


def validate_app_id(app_id: str) -> bool:
    return APP_ID_RE.fullmatch(app_id) is not None


def render_template(template_dir: Path, out_dir: Path, app_id: str, title: str) -> list[Path]:
    if not validate_app_id(app_id):
        raise ValueError("invalid app id")
    package_name = f"zogo_{app_id}"
    rendered: list[Path] = []
    for source in sorted(template_dir.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(template_dir)
        relative_text = str(relative).replace("{{package_name}}", package_name)
        target = out_dir / relative_text
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        text = text.replace("{{app_id}}", app_id)
        text = text.replace("{{app_title}}", title)
        text = text.replace("{{package_name}}", package_name)
        target.write_text(text, encoding="utf-8", newline="\n")
        rendered.append(target)
    return rendered
