"""Mission-engine settings helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


class MissionSettings(Protocol):
    @property
    def approval_ttl_seconds(self) -> int: ...


def app_id_upper(app_id: str) -> str:
    return "".join(
        character if "A" <= character <= "Z" or "0" <= character <= "9" else "_"
        for character in app_id.upper()
    )


def effective_approval_ttl(
    app_id: str,
    settings: MissionSettings,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Return the app override or the global approval TTL."""

    import os

    source = os.environ if environ is None else environ
    name = f"ZOGO_APPROVAL_TTL_SECONDS_{app_id_upper(app_id)}"
    raw = source.get(name)
    if raw is None or raw.strip() == "":
        return settings.approval_ttl_seconds
    value = int(raw)
    if not 60 <= value <= 86400:
        raise ValueError(f"{name} must be between 60 and 86400")
    return value
