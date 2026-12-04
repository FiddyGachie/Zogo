"""Local_Checkout_Exclusions and name rules shared by ``local_checkout`` and ``zip`` (R30.5, R33.9).

Pure functions and constants only: no file-system access, no import of a provider module.
"""

from __future__ import annotations

EXCLUDED_DIRECTORY_NAMES = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "build",
        "dist",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".hypothesis",
        ".cache",
        ".tox",
        ".turbo",
        ".next",
        "coverage",
        "htmlcov",
    }
)
RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def exclusion_category(name: str, *, is_dir: bool) -> str | None:
    """Return ``env_file``, ``directory`` or ``None`` for one entry name (case-insensitive)."""
    folded = name.casefold()
    if folded == ".env" or folded.startswith(".env."):
        return "env_file"
    if is_dir and folded in EXCLUDED_DIRECTORY_NAMES:
        return "directory"
    return None


def is_reserved_device_name(segment: str) -> bool:
    """``CON``, ``COM1`` and so on, with or without an extension, case-insensitive."""
    return segment.split(".", 1)[0].rstrip(" ").upper() in RESERVED_DEVICE_NAMES


def unsafe_segment(name: str) -> bool:
    """R3.8 style and Windows rules for one path segment."""
    if name in {"", ".", ".."}:
        return True
    if any(ch in name for ch in ("\\", "/", ":", "\x00")) or any(ord(ch) < 32 for ch in name):
        return True
    if name.endswith((".", " ")):
        return True
    return is_reserved_device_name(name)
