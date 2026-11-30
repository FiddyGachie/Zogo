"""Issue credential scope validation."""

from __future__ import annotations


def issue_credential_acceptable(scopes: tuple[str, ...] | list[str] | None, attested: bool) -> bool:
    if scopes:
        allowed = {"public_repo", "repo"}
        return all(scope in allowed for scope in scopes)
    return attested
