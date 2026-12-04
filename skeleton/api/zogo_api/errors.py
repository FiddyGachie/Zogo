"""Error_Envelope model and the error-code table (Requirements 3.4, 11.3, 11.9, 11.10, 11.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import BaseModel, ConfigDict

# error.code -> HTTP status, exactly the design's error-code table.
ERROR_STATUS: Final[Mapping[str, int]] = {
    "tenant_selection_required": 400,
    "unauthenticated": 401,
    "no_membership": 403,
    "tenant_not_permitted": 403,
    "forbidden": 403,
    "not_found": 404,
    "method_not_allowed": 405,
    "duplicate_app_id": 409,
    "payload_too_large": 413,
    "validation_error": 422,
    "client_tenant_id_rejected": 422,
    "client_app_id_rejected": 422,
    "invalid_manifest": 422,
    "unsupported_manifest_version": 422,
    "unknown_module": 422,
    "invalid_storage_key": 422,
    "internal_error": 500,
    "auth_provider_unavailable": 503,
    "storage_unavailable": 503,
    "repository_already_connected": 409,
    "remediation_already_requested": 409,
    "patch_not_supported_for_finding": 422,
    "scan_format_unsupported": 422,
    "remediation_disabled": 503,
    "remediation_policy_misconfigured": 503,
    "remediation_not_applied": 409,
    "self_approval_forbidden": 403,
    "simulation_already_running": 409,
    "simulation_not_running": 409,
    "incident_not_open": 409,
    "containment_in_progress": 409,
    "containment_already_requested": 409,
    "investigation_already_requested": 409,
    "acknowledgement_required": 409,
    "idempotency_key_conflict": 409,
    "unsupported_media_type": 415,
    "batch_too_large": 422,
    "advance_too_large": 422,
    "personal_data_field_rejected": 422,
    "personal_data_detected": 422,
    "device_type_unsupported": 422,
    "capability_declared_by_client": 422,
    "registry_limit_exceeded": 422,
    "scenario_unknown": 422,
    "failure_mode_unknown": 422,
    "containment_not_available": 422,
    "app_selection_required": 400,  # R2.7
    "unknown_mission_type": 422,  # R2.11
    "invalid_mission_type": 422,  # R18.1: a type without a required verification rule
    "capability_not_permitted": 403,  # R2.13
    "app_id_rejected": 422,
    "tenant_id_rejected": 422,
    "rate_limited": 429,
    "mission_quota_exceeded": 429,
    "mission_not_in_needs_attention": 409,
    "reconcile_action_not_applicable": 409,
    "mission_terminal": 409,
    "reconciliation_required": 409,
    "reconciliation_evidence_required": 422,
    "approval_not_pending": 409,  # R12.8
    "approval_expired": 409,  # R12.9
    "feature_disabled": 503,
    "containment_disabled": 503,
    "containment_policy_misconfigured": 503,
    # Git provider codes (design error-code table; R2.6, R2.13, R2.22, R3.15, R27.6, R30.12).
    "provider_not_enabled": 422,
    "credential_write_scope_detected": 422,
    "provider_base_url_not_allowed": 503,
    "git_provider_unavailable": 503,
    "git_provider_rate_limited": 503,
}

# Status codes of framework HTTPException that have a table code.
STATUS_CODE_NAMES: Final[Mapping[int, str]] = {
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    422: "validation_error",
    500: "internal_error",
}

GENERIC_HTTP_ERROR: Final = "http_error"
INTERNAL_ERROR_MESSAGE: Final = "Internal server error"


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    correlation_id: str
    details: list[dict[str, Any]] = []


class ErrorEnvelope(BaseModel):
    """``{"error": {code, message, correlation_id, details}}``."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorBody


class ApiError(Exception):
    """A domain error that maps to one row of the error-code table."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        if code not in ERROR_STATUS:
            raise ValueError("unknown error code")
        super().__init__(code)
        self.code = code
        self.status_code = ERROR_STATUS[code]
        self.message = message
        self.details = details or []
        self.headers = dict(headers or {})
