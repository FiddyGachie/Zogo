"""Privacy checks for Home registry text and untrusted free-text inputs."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

FORBIDDEN_FIELDS = frozenset(
    {
        "email",
        "phone",
        "address",
        "street",
        "postcode",
        "latitude",
        "longitude",
        "gps",
        "camera",
        "video_url",
        "image",
        "audio",
        "birth_date",
        "ssn",
        "photo",
    }
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\s().-]*){7,}(?!\d)")
_ADDRESS = re.compile(
    r"\b\d+\s+\w+(?:\s+\w+){0,3}\s+"
    r"(?:street|st|road|rd|avenue|ave|lane|ln)\b",
    re.IGNORECASE,
)
_BIDI = frozenset(chr(code) for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def find_forbidden_field(value: object, path: str = "") -> str | None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            name = str(key)
            current = f"{path}.{name}" if path else name
            if name.casefold() in FORBIDDEN_FIELDS:
                return current
            found = find_forbidden_field(child, current)
            if found:
                return found
    elif isinstance(value, list | tuple):
        for index, child in enumerate(value):
            found = find_forbidden_field(child, f"{path}[{index}]")
            if found:
                return found
    return None


def personal_data_kind(value: str) -> str | None:
    if _EMAIL.search(value):
        return "email"
    if _PHONE.search(value):
        return "telephone"
    if _ADDRESS.search(value):
        return "street_address"
    return None


def sanitize_text(value: str, max_length: int) -> str:
    if any(character in _BIDI for character in value):
        raise ValueError("validation_error")
    cleaned = "".join(
        character if character in "\n\t" or unicodedata.category(character) != "Cc" else "\ufffd"
        for character in value
    )
    return cleaned[:max_length]
