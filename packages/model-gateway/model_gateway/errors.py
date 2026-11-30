"""Closed set of model gateway failures."""

from __future__ import annotations

from typing import Literal


ModelGatewayErrorCode = Literal[
    "model_unavailable",
    "model_timeout",
    "model_rate_limited",
    "model_auth_failed",
    "model_request_invalid",
    "model_response_invalid",
    "model_feature_unsupported",
    "provider_not_enabled",
]


class ModelGatewayError(Exception):
    def __init__(self, code: ModelGatewayErrorCode, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
