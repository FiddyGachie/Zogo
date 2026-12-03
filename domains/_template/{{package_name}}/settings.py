"""Validated, secret-safe settings for {{app_title}}.

Naming convention: every domain setting is an environment variable named
``ZOGO_{{APP_ID}}_<FIELD>``. Platform per-app variables (database URL, storage keys, approval
TTL) follow a different convention, ``ZOGO_<KIND>_{{APP_ID}}``, and are owned by the platform.

``get_settings()`` returns one cached, frozen instance. ``load_settings()`` always re-reads the
environment (use it in tests). Invalid values raise ``{{AppTitle}}SettingsError``, which names the
variable and never echoes the value.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

ENV_PREFIX = "ZOGO_{{APP_ID}}_"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class {{AppTitle}}SettingsError(ValueError):
    """Names invalid settings without including any submitted value."""

    def __init__(self, variables: list[str]) -> None:
        self.variables = tuple(sorted(set(variables)))
        super().__init__("invalid {{app_id}} settings: " + ", ".join(self.variables))


class {{app_id | upper}}_Settings(BaseSettings):
    """All settings of the {{app_title}} domain.

    ``extra="ignore"`` is deliberate: the process environment holds thousands of unrelated
    variables. Every declared field is validated, and ``validate_default`` also validates the
    defaults so a wrong default fails in tests, not in production.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=None,  # the platform loads .env once; the domain never reads files itself
        extra="ignore",
        frozen=True,
        validate_default=True,
    )

    # Example setting. Environment variable: ZOGO_{{APP_ID}}_EXAMPLE_SETTING.
    # Replace it with the settings your domain needs. Use SecretStr for any secret value.
    example_setting: str = Field(
        default="example",
        description="Lowercase letters, digits and hyphens, 1 to 64 characters.",
    )

    @field_validator("example_setting")
    @classmethod
    def _validate_example_setting(cls, value: str) -> str:
        if not _SLUG.fullmatch(value):
            raise ValueError("must be 1 to 64 characters of a-z, 0-9 and '-'")
        return value


def load_settings() -> {{app_id | upper}}_Settings:
    """Read and validate the environment. Logs each invalid variable name, never its value."""
    try:
        return {{app_id | upper}}_Settings()
    except ValidationError as error:
        variables = [
            ENV_PREFIX + str(issue["loc"][0]).upper()
            for issue in error.errors(include_input=False)
            if issue["loc"]
        ]
        for variable in sorted(set(variables)):
            logger.error("invalid_{{app_id}}_setting variable=%s", variable)
        raise {{AppTitle}}SettingsError(variables or [ENV_PREFIX + "*"]) from None


@lru_cache(maxsize=1)
def get_settings() -> {{app_id | upper}}_Settings:
    """The process-wide settings singleton. Call ``get_settings.cache_clear()`` in tests."""
    return load_settings()
