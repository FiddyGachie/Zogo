from __future__ import annotations

import re
from pathlib import Path

APP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
# The title is rendered into Python docstrings, YAML and Markdown. Restrict it to characters that
# cannot terminate a string, a docstring or a YAML scalar.
TITLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}$")


def validate_app_id(app_id: str) -> bool:
    return APP_ID_RE.fullmatch(app_id) is not None


def validate_title(title: str) -> bool:
    return TITLE_RE.fullmatch(title) is not None


def pascal_case(app_id: str) -> str:
    """``my_app`` -> ``MyApp``: a valid Python class-name stem."""
    return "".join(part.capitalize() for part in app_id.split("_") if part)


def token_map(app_id: str, title: str) -> tuple[tuple[str, str], ...]:
    """Ordered ``(token, value)`` pairs. Longer tokens come first so none shadows another."""
    return (
        ("{{app_id | upper}}", app_id.upper()),
        ("{{APP_ID}}", app_id.upper()),
        ("{{AppTitle}}", pascal_case(app_id)),
        ("{{app_title}}", title),
        ("{{package_name}}", f"zogo_{app_id}"),
        ("{{app_id}}", app_id),
    )


def render_template(template_dir: Path, out_dir: Path, app_id: str, title: str) -> list[Path]:
    if not validate_app_id(app_id):
        raise ValueError("invalid app id")
    if not validate_title(title):
        raise ValueError("invalid title")
    tokens = token_map(app_id, title)
    rendered: list[Path] = []
    for source in sorted(template_dir.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(template_dir)
        relative_text = str(relative)
        for token, value in tokens:
            relative_text = relative_text.replace(token, value)
        target = out_dir / relative_text
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        for token, value in tokens:
            text = text.replace(token, value)
        target.write_text(text, encoding="utf-8", newline="\n")
        rendered.append(target)
    return rendered
