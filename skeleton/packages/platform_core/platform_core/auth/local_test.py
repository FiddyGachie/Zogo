"""Local_Test_Auth: deterministic ``test:<subject>`` tokens for local and test use.

Requirements 4.1, 4.2, 4.3, 4.6, 4.7 and 18.5. Only the seeded subjects of ``zogo-local`` are
accepted, and only when ``ZOGO_ENV`` is ``local`` or ``test``. Whether a subject is seeded is asked
through the identity-lookup path (``platform.memberships_for_subject(issuer, subject)``), injected
as a ``SubjectLookup``.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Final, Protocol

from sqlalchemy import Engine, text

from . import AuthFailure, Identity

LOCAL_ISSUER: Final = "zogo-local"
INSECURE_AUTH_MODE: Final = "insecure_auth_mode"
LOCAL_TEST_ENVIRONMENTS: Final[frozenset[str]] = frozenset({"local", "test"})
TOKEN_PREFIX: Final = "test:"  # noqa: S105  (token scheme prefix, not a credential)

_SUBJECT_PATTERN: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")

_logger = logging.getLogger("platform_core.auth.local_test")


class InsecureAuthModeError(Exception):
    """``local_test`` auth was requested in an environment where it is not allowed."""

    code: Final = INSECURE_AUTH_MODE

    def __init__(self) -> None:
        super().__init__(INSECURE_AUTH_MODE)


class SubjectLookup(Protocol):
    """Answers whether an Identity_Key has at least one membership."""

    async def is_known(self, issuer: str, subject: str) -> bool:
        """Return True when ``(issuer, subject)`` has a membership."""
        ...


class EngineSubjectLookup:
    """``SubjectLookup`` backed by ``platform.memberships_for_subject`` on the platform engine."""

    _SQL = text("SELECT 1 FROM platform.memberships_for_subject(:issuer, :subject) LIMIT 1")

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    async def is_known(self, issuer: str, subject: str) -> bool:
        """Run the lookup function in a worker thread."""
        return await asyncio.to_thread(self._query, issuer, subject)

    def _query(self, issuer: str, subject: str) -> bool:
        with self._engine.connect() as conn:
            row = conn.execute(self._SQL, {"issuer": issuer, "subject": subject}).first()
            conn.rollback()
        return row is not None


class LocalTestAuth:
    """Accept ``test:<subject>`` for seeded subjects and return an ``zogo-local`` Identity."""

    def __init__(self, *, env: str, lookup: SubjectLookup) -> None:
        if env not in LOCAL_TEST_ENVIRONMENTS:
            raise InsecureAuthModeError
        self._env = env
        self._lookup = lookup

    async def authenticate(self, bearer_token: str) -> Identity:
        """Return the seeded Identity or raise ``AuthFailure``."""
        # Defence in depth (R4.3): never accept a test token outside local and test.
        if self._env not in LOCAL_TEST_ENVIRONMENTS:
            raise AuthFailure("unauthenticated")
        if not bearer_token.startswith(TOKEN_PREFIX):
            raise AuthFailure("unauthenticated")
        subject = bearer_token[len(TOKEN_PREFIX) :]
        if _SUBJECT_PATTERN.fullmatch(subject) is None:
            raise AuthFailure("unauthenticated")
        try:
            known = await self._lookup.is_known(LOCAL_ISSUER, subject)
        except Exception:
            _logger.error(
                "local test auth subject lookup failed", extra={"auth_mode": "local_test"}
            )
            raise AuthFailure("provider_unavailable") from None
        if not known:
            raise AuthFailure("unauthenticated")
        _logger.warning(
            "authenticated with local test auth auth_mode=local_test",
            extra={"auth_mode": "local_test"},
        )
        return Identity(subject=subject, issuer=LOCAL_ISSUER)
