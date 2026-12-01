from __future__ import annotations

import re
from pathlib import PurePosixPath

_SPECIFIER = re.compile(
    r"""(?:\bfrom\s*|^\s*import\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|\bimport\s*)["']([^"']+)["']""",
    re.MULTILINE,
)


def strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", source, flags=re.MULTILINE)


def extract_specifiers(source: str) -> list[str]:
    cleaned = strip_comments(source)
    result: list[str] = []
    for match in re.finditer(
        r"(?<![\w])(?:from\s+|import\s*\(\s*|require\s*\(\s*)?([\"'])([^\"']+)\1", cleaned
    ):
        spec = match.group(2)
        if spec.startswith(".") or "/" in spec:
            result.append(spec)
    for match in re.finditer(r"\b(?:export\s+)?(?:from\s+)([\"'])([^\"']+)\1", cleaned):
        result.append(match.group(2))
    for match in re.finditer(r"""^\s*import\s+["']([^"']+)["']""", cleaned, flags=re.MULTILINE):
        result.append(match.group(1))
    return list(dict.fromkeys(result))


def resolve_relative(path: str, specifier: str) -> str:
    if not specifier.startswith("."):
        return specifier
    base = str(PurePosixPath(path).parent)
    return str(PurePosixPath(base) / specifier)
