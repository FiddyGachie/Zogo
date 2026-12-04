"""Maps provider outcomes to Error_Envelope errors (R24.9, R24.16, R27.6, R3.15, R30.12).

Bodies carry a fixed message per code and field paths only: never provider text, a host, an
address, a path, a credential name or a token. ``Retry-After`` is set only for a rate limit whose
provider wait is at most 30 seconds (R2.22).
"""

from __future__ import annotations

import re
from typing import Final

from zogo_api.errors import ApiError

from .providers.http_client import ProviderError

MAX_RETRY_AFTER_SECONDS: Final = 30

_MESSAGES: Final[dict[str, str]] = {
    "provider_not_enabled": "Provider is not enabled",
    "credential_write_scope_detected": "Credential has a write scope",
    "provider_base_url_not_allowed": "Provider address is not allowed",
    "git_provider_unavailable": "Git provider is unavailable",
    "git_provider_rate_limited": "Git provider rate limit reached",
}

# Provider outcomes whose own table entry belongs to a later task. Until then they use the
# existing ``validation_error`` code with the field path that the caller must correct.
_FIELD_FOR_CODE: Final[dict[str, str]] = {
    "provider_credential_rejected": "credential_ref",
    "credential_ref_unknown": "credential_ref",
    "credential_scope_unverifiable": "read_only_attestation",
    "repository_not_accessible": "full_name",
}

_SCOPE_NAME = re.compile(r"[A-Za-z0-9_:.\-]{1,64}")


def _scope_details(error: ProviderError) -> list[dict[str, object]]:
    scopes = getattr(error, "scopes", ())
    return [
        {"scope": name if _SCOPE_NAME.fullmatch(name) else "unrecognized"}
        for name in scopes
        if isinstance(name, str)
    ]


def provider_error_to_api(error: ProviderError) -> ApiError:
    """The ``ApiError`` for a provider outcome; the status comes from ``ERROR_STATUS``."""
    code = error.code
    if code == "git_provider_rate_limited":
        wait = error.retry_after_seconds
        headers = (
            {"Retry-After": str(wait)}
            if wait is not None and 0 <= wait <= MAX_RETRY_AFTER_SECONDS
            else None
        )
        return ApiError(code, _MESSAGES[code], headers=headers)
    if code == "credential_write_scope_detected":
        return ApiError(code, _MESSAGES[code], details=_scope_details(error))
    if code in _MESSAGES:
        return ApiError(code, _MESSAGES[code])
    field = _FIELD_FOR_CODE.get(code)
    if field is not None:
        return ApiError(
            "validation_error",
            "Request validation failed",
            details=[{"loc": ["body", field], "msg": "Invalid value"}],
        )
    return ApiError("git_provider_unavailable", _MESSAGES["git_provider_unavailable"])
