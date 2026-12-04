"""Entry-name normalisation, unsafe-name rules and exclusions (R33.4, R33.9). Pure functions."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from zogo_cloud.exclusions import exclusion_category, unsafe_segment
from zogo_cloud.zip.limits import MAX_NAME_BYTES, MAX_SEGMENT_BYTES, ZipRejected

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_UNSAFE = "zip_entry_unsafe_path"
_TOO_LONG = "zip_name_too_long"


@dataclass(frozen=True)
class NormalisedName:
    segments: tuple[str, ...]
    is_dir: bool

    @property
    def path(self) -> str:
        return "/".join(self.segments)


def _has_control(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _split(raw: str) -> tuple[tuple[str, ...], bool]:
    """Spec steps of R33.4 after the absolute-name checks; raises ``zip_entry_unsafe_path``."""
    text = raw.replace("\\", "/")
    if text.startswith("/") or _DRIVE_RE.match(text):  # also covers ``//`` and ``\\``
        raise ZipRejected(_UNSAFE)
    is_dir = text.endswith("/")
    if text.startswith("./"):
        text = text[2:]
    segments = tuple(seg for seg in text.split("/") if seg not in {"", "."})
    if not segments or any(unsafe_segment(seg) for seg in segments):
        raise ZipRejected(_UNSAFE)  # also catches ``..``, ``:``, trailing dot or space, devices
    return segments, is_dir


def normalise_entry_name(raw: str) -> NormalisedName:
    """Normalise one declared entry name or raise ``ZipRejected`` (unsafe path or name too long).

    ``raw`` is the name as the archive declares it, decoded (UTF-8 flag, otherwise CP437) and not
    yet altered by ``zipfile`` (use ``ZipInfo.orig_filename``). The result is Unicode NFC. A name
    whose NFKC form would be unsafe (full-width ``/`` or ``..`` for example) is rejected too.
    """
    if _has_control(raw):
        raise ZipRejected(_UNSAFE)
    composed = unicodedata.normalize("NFC", raw)
    segments, is_dir = _split(composed)
    compat = unicodedata.normalize("NFKC", composed)
    if compat != composed:
        _split(compat)
        if _has_control(compat):
            raise ZipRejected(_UNSAFE)
    try:
        encoded = [seg.encode("utf-8") for seg in segments]  # lone surrogates cannot be written
    except UnicodeEncodeError as exc:
        raise ZipRejected(_UNSAFE) from exc
    if any(len(item) > MAX_SEGMENT_BYTES for item in encoded):
        raise ZipRejected(_TOO_LONG)
    if len("/".join(segments).encode("utf-8")) > MAX_NAME_BYTES:
        raise ZipRejected(_TOO_LONG)
    return NormalisedName(segments, is_dir)


def duplicate_key(path: str) -> str:
    """Case-insensitive identity of a normalised path (R33.3 uniqueness)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def is_excluded(segments: tuple[str, ...], *, is_dir: bool) -> str | None:
    """Return ``env_file``, ``directory`` or ``None``; every ancestor counts as a directory."""
    last = len(segments) - 1
    for position, segment in enumerate(segments):
        category = exclusion_category(segment, is_dir=is_dir or position != last)
        if category is not None:
            return category
    return None
