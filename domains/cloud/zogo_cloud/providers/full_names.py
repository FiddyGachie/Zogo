"""Per-provider ``full_name``, ``provider_instance`` and ``ref`` validators (R24.1 to R24.6, R30.2).

Every function is pure and deterministic. Rejections never echo the rejected value.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Final

from .credential import CREDENTIAL_REF_PATTERN

PROVIDER_IDS: Final[tuple[str, ...]] = ("github", "gitlab", "local_fixture", "local_checkout")
GITLAB_COM_LABEL: Final = "gitlab-com"
LOCAL_CHECKOUT_PREFIX: Final = "local"
GITLAB_MIN_SEGMENTS: Final = 2
GITLAB_MAX_SEGMENTS: Final = 21
GITLAB_MAX_TOTAL: Final = 512

_GITHUB_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
_GITLAB_SEGMENT = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,99})")
_GITLAB_FORBIDDEN_SUFFIXES: Final = (".", ".git", ".atom")
_INSTANCE_LABEL = re.compile(r"[a-z][a-z0-9-]{0,31}")
_REF = re.compile(r"[A-Za-z0-9._/-]{1,200}")
_REF_FORBIDDEN_SUBSTRINGS: Final = ("..", "//", "@{")


class FullNameError(ValueError):
    """A rejected identifier. The message names the rule family, never the value."""


def _is_printable_ascii(value: str) -> bool:
    return all(0x21 <= ord(char) <= 0x7E for char in value)


def _segments(full_name: str) -> list[str]:
    if not full_name or not _is_printable_ascii(full_name) or "\\" in full_name or "%" in full_name:
        raise FullNameError("invalid full_name")
    parts = full_name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise FullNameError("invalid full_name")
    return parts


def _check_repo_name(name: str) -> None:
    if not _REPO_NAME.fullmatch(name) or name in {".", ".."} or name.endswith(".git"):
        raise FullNameError("invalid full_name")


def validate_github_full_name(full_name: str) -> str:
    """``owner/repo`` for ``github`` and ``local_fixture`` (R24.2)."""
    parts = _segments(full_name)
    if len(parts) != 2 or not _GITHUB_OWNER.fullmatch(parts[0]):
        raise FullNameError("invalid full_name")
    _check_repo_name(parts[1])
    return full_name


def validate_gitlab_full_name(full_name: str) -> str:
    """2 to 21 segments, 100 characters per segment, 512 in total (R24.3)."""
    if len(full_name) > GITLAB_MAX_TOTAL:
        raise FullNameError("invalid full_name")
    parts = _segments(full_name)
    if not GITLAB_MIN_SEGMENTS <= len(parts) <= GITLAB_MAX_SEGMENTS:
        raise FullNameError("invalid full_name")
    for part in parts:
        if not _GITLAB_SEGMENT.fullmatch(part) or part.endswith(_GITLAB_FORBIDDEN_SUFFIXES):
            raise FullNameError("invalid full_name")
    return full_name


def validate_local_checkout_full_name(full_name: str) -> str:
    """``local/{name}`` where ``name`` follows the repository-name rule (R30.2)."""
    parts = _segments(full_name)
    if len(parts) != 2 or parts[0] != LOCAL_CHECKOUT_PREFIX:
        raise FullNameError("invalid full_name")
    _check_repo_name(parts[1])
    return full_name


def validate_full_name(provider_id: str, full_name: str) -> str:
    """Validate ``full_name`` with the validator of ``provider_id``."""
    if provider_id in {"github", "local_fixture"}:
        return validate_github_full_name(full_name)
    if provider_id == "gitlab":
        return validate_gitlab_full_name(full_name)
    if provider_id == "local_checkout":
        return validate_local_checkout_full_name(full_name)
    raise FullNameError("unsupported provider")


def validate_ref(ref: str) -> str:
    """Validate a Git ``ref`` (R24.6)."""
    if (
        not _REF.fullmatch(ref)
        or ref[0] in {"/", "-"}
        or ref.endswith(("/", ".lock"))
        or any(item in ref for item in _REF_FORBIDDEN_SUBSTRINGS)
    ):
        raise FullNameError("invalid ref")
    return ref


def resolve_provider_instance(
    provider_id: str, provider_instance: str | None, allowed_labels: Collection[str]
) -> str | None:
    """Return the effective instance label (R24.1).

    Only ``gitlab`` accepts an instance; it defaults to ``gitlab-com`` and must name
    ``gitlab-com`` or an entry of the allowlist (``allowed_labels``).
    """
    if provider_id != "gitlab":
        if provider_instance is not None:
            raise FullNameError("invalid provider_instance")
        return None
    label = GITLAB_COM_LABEL if provider_instance is None else provider_instance
    if not _INSTANCE_LABEL.fullmatch(label) or (
        label != GITLAB_COM_LABEL and label not in allowed_labels
    ):
        raise FullNameError("invalid provider_instance")
    return label


def canonical_names_match(requested: str, canonical: str) -> bool:
    """Case-insensitive comparison of the requested and the provider's canonical name (R24.5)."""
    return requested.casefold() == canonical.casefold()


def connection_key(
    provider_id: str, provider_instance: str | None, canonical_full_name: str
) -> tuple[str, str, str]:
    """Identity of a Repository_Connection within a tenant and app (R24.6)."""
    return (provider_id, provider_instance or "", canonical_full_name.lower())


def connection_request_violations(
    *,
    provider_id: str,
    provider_instance: str | None,
    full_name: str,
    credential_ref: str | None,
    read_only_attestation: bool | None,
    allowed_labels: Collection[str],
) -> list[str]:
    """Names of the request fields that break a rule of R2.2, R24.1 to R24.4 or R30.3."""
    fields: list[str] = []
    try:
        resolve_provider_instance(provider_id, provider_instance, allowed_labels)
    except FullNameError:
        fields.append("provider_instance")
    try:
        validate_full_name(provider_id, full_name)
    except FullNameError:
        fields.append("full_name")
    if provider_id == "local_checkout":
        if credential_ref is not None:
            fields.append("credential_ref")
        if read_only_attestation is not None:
            fields.append("read_only_attestation")
    elif credential_ref is None or not CREDENTIAL_REF_PATTERN.fullmatch(credential_ref):
        fields.append("credential_ref")
    return fields
