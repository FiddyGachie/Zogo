"""Deterministic text, Markdown and CSV document parsing."""

from __future__ import annotations

import csv
import io


def parse_text(payload: bytes, media_type: str) -> list[tuple[str, str]]:
    if len(payload) > 26214400:
        raise ValueError("payload_too_large")
    if media_type not in {"text/plain", "text/markdown", "text/csv"}:
        raise ValueError("unsupported_media_type")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("invalid_document") from exc
    if media_type == "text/csv":
        return _parse_csv(text)
    lines = text.splitlines()
    return [(f"L{index}-L{index}", line) for index, line in enumerate(lines, start=1)]


def _parse_csv(text: str) -> list[tuple[str, str]]:
    rows = list(csv.reader(io.StringIO(text)))
    if any(len(row) > 10000 for row in rows):
        raise ValueError("invalid_document")
    return [(f"R{index}-R{index}", ",".join(row)) for index, row in enumerate(rows, start=1)]
