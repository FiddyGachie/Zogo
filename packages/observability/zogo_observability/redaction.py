"""Redactor: removes secrets from log content (Requirements 11.5, 11.6)."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from fnmatch import fnmatchcase
from typing import Any

REDACTED = "[REDACTED]"
MIN_SECRET_LENGTH = 8

_KEY_PATTERN = re.compile(
    r"authorization|cookie|set-cookie|password|secret|token|api_key|access_key"
    r"|private_key|client_secret",
    re.IGNORECASE,
)
_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
_SECRET_ENV_GLOBS = (
    "ZOGO_*_SECRET*",
    "ZOGO_*_KEY*",
    "ZOGO_*_TOKEN*",
    "ZOGO_DATABASE_URL*",
)
_PASSTHROUGH = (int, float, bool, type(None))


def is_sensitive_key(key: str) -> bool:
    """Case-insensitive key rule. ``-`` is treated as ``_`` so ``x-api-key`` matches."""
    return (
        _KEY_PATTERN.search(key) is not None
        or _KEY_PATTERN.search(key.replace("-", "_")) is not None
    )


class Redactor:
    """Applies the key rule, the secret-environment-value rule and the JWT rule.

    Secret values are read from ``env`` (default ``os.environ``) on every call, so
    values set after construction are covered. Values shorter than 8 characters are
    ignored to avoid destroying ordinary text.
    """

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self._env = env

    def _secret_values(self) -> list[str]:
        env = os.environ if self._env is None else self._env
        values = {
            value
            for name, value in env.items()
            if len(value) >= MIN_SECRET_LENGTH
            and any(fnmatchcase(name, glob) for glob in _SECRET_ENV_GLOBS)
        }
        return sorted(values, key=len, reverse=True)

    def redact_text(self, text: str) -> str:
        """Replace secret environment values and JWT-shaped substrings in ``text``."""
        for value in self._secret_values():
            text = text.replace(value, REDACTED)
        return _JWT_PATTERN.sub(REDACTED, text)

    def redact(self, value: Any) -> Any:
        """Recursively redact ``value``.

        Mapping values under sensitive keys are replaced entirely. Strings go through
        :meth:`redact_text`. Objects of unknown type are rendered with ``str`` and
        redacted, so no secret can hide behind a custom ``__str__`` at format time.
        """
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, _PASSTHROUGH):
            return value
        if isinstance(value, Mapping):
            result: dict[str, Any] = {}
            for key, item in value.items():
                text_key = key if isinstance(key, str) else str(key)
                if is_sensitive_key(text_key):
                    result[self.redact_text(text_key)] = REDACTED
                else:
                    result[self.redact_text(text_key)] = self.redact(item)
            return result
        if isinstance(value, tuple):
            return tuple(self.redact(item) for item in value)
        if isinstance(value, (list, set, frozenset)):
            return [self.redact(item) for item in value]
        return self.redact_text(str(value))
