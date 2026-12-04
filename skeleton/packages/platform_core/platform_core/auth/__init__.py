"""Authentication interfaces (Requirement 3.1).

An Auth_Adapter turns a bearer token into an ``Identity`` or raises ``AuthFailure``. Failures carry
only a fixed reason, never the token, issuer URL, audience or library text (Requirement 3.7).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, get_args

AuthFailureReason = Literal["unauthenticated", "provider_unavailable"]

_REASONS: frozenset[str] = frozenset(get_args(AuthFailureReason))


@dataclass(frozen=True)
class Identity:
    """Validated subject and issuer. The Identity_Key is ``(issuer, subject)``."""

    subject: str
    issuer: str

    @property
    def key(self) -> tuple[str, str]:
        """Return the Identity_Key ``(issuer, subject)``."""
        return (self.issuer, self.subject)


class AuthFailure(Exception):
    """Authentication failed. ``reason`` is the only information it carries."""

    reason: AuthFailureReason

    def __init__(self, reason: AuthFailureReason) -> None:
        if reason not in _REASONS:
            raise ValueError("invalid AuthFailure reason")
        super().__init__(reason)
        self.reason = reason


class AuthAdapter(Protocol):
    """Contract implemented by every Auth_Adapter."""

    async def authenticate(self, bearer_token: str) -> Identity:
        """Return the Identity for ``bearer_token`` or raise ``AuthFailure``."""
        ...


__all__ = ["AuthAdapter", "AuthFailure", "AuthFailureReason", "Identity"]
