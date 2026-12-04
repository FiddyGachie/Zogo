"""Credential scope classification and retry helpers."""

from __future__ import annotations

import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

CREDENTIAL_REF_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")

CODE_WRITE_SCOPE_DETECTED: Final = "credential_write_scope_detected"
CODE_SCOPE_UNVERIFIABLE: Final = "credential_scope_unverifiable"


@dataclass(frozen=True)
class CredentialCheck:
    """An accepted Credential_Check; ``scopes`` holds names only."""

    result: str
    method: str
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CredentialRejection:
    """A rejected Credential_Check; ``offending_scopes`` names scopes, never a token."""

    code: str
    offending_scopes: tuple[str, ...] = ()


def classify_github_scopes(
    header_present: bool,
    scopes: Sequence[str],
    attested: bool,
) -> CredentialCheck | CredentialRejection:
    """Pure GitHub classifier over an ``X-OAuth-Scopes`` observation (R2.5 to R2.8).

    Header present with an empty list or only ``read:`` scopes is ``read_only_verified``; any other
    scope is ``credential_write_scope_detected``; no header needs the attestation.
    """
    if header_present:
        values = tuple(scopes)
        offending = tuple(scope for scope in values if not scope.startswith("read:"))
        if offending:
            return CredentialRejection(CODE_WRITE_SCOPE_DETECTED, offending)
        return CredentialCheck("read_only_verified", "x_oauth_scopes", values)
    if attested:
        return CredentialCheck("scope_undetectable_attested", "attestation")
    return CredentialRejection(CODE_SCOPE_UNVERIFIABLE)


GITLAB_READ_SCOPES: Final = frozenset({"read_api", "read_repository", "read_user"})


def classify_gitlab_scopes(
    inspected: bool,
    scopes: Sequence[str],
    attested: bool,
) -> CredentialCheck | CredentialRejection:
    """Pure GitLab classifier over a token self-inspection (R26.4, R26.5, R2.7, R2.8).

    A non-empty scope list whose members are all in ``GITLAB_READ_SCOPES`` is
    ``read_only_verified``. Any other member, including an unknown name, is
    ``credential_write_scope_detected`` (fail closed). An unavailable inspection or an empty
    scope list verifies nothing and needs the attestation.
    """
    values = tuple(scopes)
    if inspected and values:
        offending = tuple(scope for scope in values if scope not in GITLAB_READ_SCOPES)
        if offending:
            return CredentialRejection(CODE_WRITE_SCOPE_DETECTED, offending)
        return CredentialCheck("read_only_verified", "gitlab_token_self", values)
    if attested:
        return CredentialCheck("scope_undetectable_attested", "attestation")
    return CredentialRejection(CODE_SCOPE_UNVERIFIABLE)


def backoff_wait(n: int, rng: random.Random | None = None) -> float:
    source = rng if rng is not None else random.Random()  # noqa: S311
    maximum = min(8.0, 0.5 * (2 ** max(n - 1, 0)))
    return source.uniform(0.0, maximum)
