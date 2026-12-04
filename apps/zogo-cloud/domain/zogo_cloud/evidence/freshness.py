"""Pure evidence freshness calculations."""

from __future__ import annotations

from datetime import datetime, timedelta

MAX_AGE_DEFAULTS = {
    "repository_metadata": 86400,
    "manifest": 604800,
    "config": 604800,
    "scan": 604800,
    "secret_detection": 604800,
}


def max_age(source_type: str, settings: object | None = None) -> int:
    if source_type == "repository_metadata":
        value = getattr(settings, "max_age_metadata_seconds", None)
    elif source_type == "manifest":
        value = getattr(settings, "max_age_manifest_seconds", None)
    elif source_type == "config":
        value = getattr(settings, "max_age_config_seconds", None)
    elif source_type == "scan":
        value = getattr(settings, "max_age_scan_seconds", None)
    elif source_type == "secret_detection":
        value = getattr(settings, "max_age_secret_seconds", None)
    else:
        value = None
    return int(value) if isinstance(value, int) else MAX_AGE_DEFAULTS.get(source_type, 604800)


def fresh_until(
    observed_at: datetime, source_type: str, settings: object | None = None
) -> datetime:
    return observed_at + timedelta(seconds=max_age(source_type, settings))


def is_stale(observed_at: datetime, fresh_until_at: datetime, as_of: datetime) -> bool:
    del observed_at
    return as_of > fresh_until_at


def age_seconds(observed_at: datetime, as_of: datetime) -> int:
    return max(0, int((as_of - observed_at).total_seconds()))
