"""Mission-engine scaffold and settings tests."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from mission_core.settings import effective_approval_ttl


@dataclass(frozen=True)
class _Settings:
    approval_ttl_seconds: int = 900


def test_effective_approval_ttl_defaults_and_per_app_override() -> None:
    settings = _Settings()
    assert effective_approval_ttl("cloud", settings, {}) == 900
    assert (
        effective_approval_ttl("home", settings, {"ZOGO_APPROVAL_TTL_SECONDS_HOME": "300"})
        == 300
    )
    assert (
        effective_approval_ttl("cloud", settings, {"ZOGO_APPROVAL_TTL_SECONDS_HOME": "300"})
        == 900
    )


@pytest.mark.parametrize("value", ["59", "86401", "not-an-int"])
def test_effective_approval_ttl_rejects_invalid_override(value: str) -> None:
    with pytest.raises(ValueError):
        effective_approval_ttl(
            "home",
            _Settings(),
            {"ZOGO_APPROVAL_TTL_SECONDS_HOME": value},
        )
