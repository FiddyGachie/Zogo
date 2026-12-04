"""Typed provider read models (Requirements 25.2, 26.2).

Adapters validate a provider body into these models and return them; raw provider JSON never
reaches a Tool, a route or an Evidence_Item. Every model ignores unknown fields and is frozen.
"""

from __future__ import annotations

import re
from typing import Final, Literal, NewType

from pydantic import BaseModel, ConfigDict, Field, field_validator

from zogo_cloud.providers.credential import CredentialRejection
from zogo_cloud.providers.http_client import CODE_UNAVAILABLE, ProviderError

CommitSha = NewType("CommitSha", str)
"""A string of 40 lowercase hexadecimal characters that identifies a Git commit."""

CODE_REPOSITORY_TOO_LARGE: Final = "repository_too_large"
CODE_COMMIT_UNRESOLVED: Final = "assessment_commit_unresolved"

_HEX40 = re.compile(r"[0-9a-f]{40}")
_MODE = re.compile(r"[0-7]{6}")


def is_commit_sha(value: object) -> bool:
    return isinstance(value, str) and _HEX40.fullmatch(value) is not None


def parse_commit_sha(value: object) -> CommitSha | None:
    """The value as a Commit_SHA, or ``None`` when it is not 40 lowercase hex characters."""
    return CommitSha(value) if isinstance(value, str) and _HEX40.fullmatch(value) else None


def require_hex40(value: str, field: str) -> str:
    """Validate a caller-supplied object identifier before it goes into a URL."""
    if not _HEX40.fullmatch(value):
        raise ValueError(f"{field} must be 40 lowercase hexadecimal characters")
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)


class RepositoryMetadata(_Model):
    full_name: str = Field(min_length=3, max_length=512)
    default_branch: str = Field(min_length=1, max_length=255)
    private: bool
    visibility: Literal["public", "private", "internal"]


class TreeEntry(_Model):
    path: str = Field(min_length=1, max_length=4096)
    mode: str
    type: Literal["blob", "tree", "commit"]
    blob_sha: str = Field(alias="sha")
    size: int | None = Field(default=None, ge=0)

    @field_validator("mode")
    @classmethod
    def _mode(cls, value: str) -> str:
        if not _MODE.fullmatch(value):
            raise ValueError("mode")
        return value

    @field_validator("blob_sha")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not _HEX40.fullmatch(value):
            raise ValueError("sha")
        return value


class TreeListing(_Model):
    commit_sha: str
    entries: tuple[TreeEntry, ...]
    truncated: bool

    def ensure_complete(self) -> TreeListing:
        """R3.4: a truncated listing is ``repository_too_large``; nothing is partially used."""
        if self.truncated:
            raise ProviderError(CODE_REPOSITORY_TOO_LARGE)
        return self


class IssueRef(_Model):
    number: int = Field(ge=1)
    state: str
    title: str = ""
    url: str | None = None


class MarkerSearch(_Model):
    issues: tuple[IssueRef, ...]
    window_exhausted: bool
    """True when the page window ended while more issues may exist."""


class RateLimitInfo(_Model):
    limit: int | None
    remaining: int | None
    reset_at: str | None
    source: Literal["provider_endpoint", "response_headers", "unknown"]


class CredentialRejectedError(ProviderError):
    """A credential check that rejects the credential (write scope, or scope unverifiable).

    ``scopes`` names the offending scopes for ``error.details``; it never holds a token.
    """

    def __init__(self, rejection: CredentialRejection) -> None:
        super().__init__(rejection.code)
        self.scopes = rejection.offending_scopes


def unexpected_response() -> ProviderError:
    return ProviderError(CODE_UNAVAILABLE, "unexpected_response")
