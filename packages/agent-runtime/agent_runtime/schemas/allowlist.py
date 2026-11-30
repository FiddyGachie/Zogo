"""Explicit Pydantic schema allowlist."""

from __future__ import annotations

from pydantic import BaseModel


SCHEMA_ALLOWLIST: dict[str, type[BaseModel]] = {}


def register_schema(name: str, model: type[BaseModel]) -> None:
    if name in SCHEMA_ALLOWLIST:
        raise ValueError("duplicate schema allowlist entry")
    SCHEMA_ALLOWLIST[name] = model
