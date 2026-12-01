"""Validated, secret-safe settings for the ZOGO Cloud application."""

from __future__ import annotations

import base64
import binascii
import logging
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator
from zogo_observability.redaction import Redactor

logger = logging.getLogger(__name__)


class CloudSettingsError(ValueError):
    """Names invalid settings without including any provided values."""

    def __init__(self, variables: list[str]) -> None:
        self.variables = tuple(sorted(set(variables)))
        super().__init__("invalid Cloud settings: " + ", ".join(self.variables))


class CloudSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    env: str = "local"
    credential_refs: tuple[str, ...] = ()
    issue_credential_ref: str | None = None
    issue_credential_attested: bool = False
    git_api_base_url: str = "https://api.github.com"
    git_timeout_seconds: int = Field(default=20, ge=1, le=120)
    max_files: int = Field(default=5000, ge=100, le=50000)
    max_file_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    max_repo_bytes: int = Field(default=52_428_800, ge=1_048_576, le=524_288_000)
    max_scan_results: int = Field(default=10_000, ge=1, le=100_000)
    max_path_length: int = Field(default=6, ge=1, le=10)
    max_paths: int = Field(default=100, ge=1, le=1000)
    forecast_horizon_days: int = Field(default=30)
    max_age_metadata_seconds: int = Field(default=86_400, ge=3600, le=2_592_000)
    max_age_manifest_seconds: int = Field(default=604_800, ge=3600, le=2_592_000)
    max_age_config_seconds: int = Field(default=604_800, ge=3600, le=2_592_000)
    max_age_scan_seconds: int = Field(default=604_800, ge=3600, le=2_592_000)
    max_age_secret_seconds: int = Field(default=604_800, ge=3600, le=2_592_000)
    model_profile: str | None = None
    agent_cost_budget_micro_usd: int = Field(default=500_000, ge=0, le=100_000_000)
    secret_fingerprint_key: SecretStr
    storage_max_object_bytes: int = Field(default=26_214_400, ge=1)
    approval_ttl_seconds: int = Field(default=900, ge=60, le=86_400)

    @field_validator("env")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        if value not in {"local", "test", "staging", "production"}:
            raise ValueError("unsupported deployment environment")
        return value

    @field_validator("credential_refs")
    @classmethod
    def validate_credential_refs(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(not value or not value.replace("_", "").isalnum() for value in values):
            raise ValueError("invalid credential reference")
        if len(set(values)) != len(values):
            raise ValueError("duplicate credential reference")
        return values

    @field_validator("issue_credential_ref")
    @classmethod
    def validate_issue_credential_ref(cls, value: str | None) -> str | None:
        if value is not None and (not value or not value.replace("_", "").isalnum()):
            raise ValueError("invalid issue credential reference")
        return value

    @field_validator("forecast_horizon_days")
    @classmethod
    def validate_forecast_horizon(cls, value: int) -> int:
        if value not in {7, 30, 90}:
            raise ValueError("unsupported forecast horizon")
        return value

    @field_validator("secret_fingerprint_key")
    @classmethod
    def validate_fingerprint_key(cls, value: SecretStr) -> SecretStr:
        try:
            decoded = base64.b64decode(value.get_secret_value(), validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("invalid fingerprint key") from None
        if len(decoded) < 32:
            raise ValueError("fingerprint key is too short")
        return value

    @field_validator("git_api_base_url")
    @classmethod
    def validate_git_api_base_url(cls, value: str, info: object) -> str:
        parsed = urlsplit(value)
        env = getattr(info, "data", {}).get("env", "local")
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("invalid Git provider URL")
        if env in {"staging", "production"} and parsed.scheme != "https":
            raise ValueError("Git provider URL must use HTTPS")
        if (
            env in {"local", "test"}
            and parsed.scheme == "http"
            and parsed.hostname
            not in {
                "localhost",
                "127.0.0.1",
            }
        ):
            raise ValueError("HTTP Git provider URL must use localhost")
        return value.rstrip("/")

    @property
    def fingerprint_key_bytes(self) -> bytes:
        """Return decoded key bytes only for the in-process detector."""
        return base64.b64decode(self.secret_fingerprint_key.get_secret_value(), validate=True)


_FIELD_ENV = {
    "env": "ZOGO_ENV",
    "credential_refs": "ZOGO_CLOUD_CREDENTIAL_REFS",
    "issue_credential_ref": "ZOGO_CLOUD_ISSUE_CREDENTIAL_REF",
    "issue_credential_attested": "ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED",
    "git_api_base_url": "ZOGO_CLOUD_GIT_API_BASE_URL",
    "git_timeout_seconds": "ZOGO_CLOUD_GIT_TIMEOUT_SECONDS",
    "max_files": "ZOGO_CLOUD_MAX_FILES",
    "max_file_bytes": "ZOGO_CLOUD_MAX_FILE_BYTES",
    "max_repo_bytes": "ZOGO_CLOUD_MAX_REPO_BYTES",
    "max_scan_results": "ZOGO_CLOUD_MAX_SCAN_RESULTS",
    "max_path_length": "ZOGO_CLOUD_MAX_PATH_LENGTH",
    "max_paths": "ZOGO_CLOUD_MAX_PATHS",
    "forecast_horizon_days": "ZOGO_CLOUD_FORECAST_HORIZON_DAYS",
    "max_age_metadata_seconds": "ZOGO_CLOUD_MAX_AGE_METADATA_SECONDS",
    "max_age_manifest_seconds": "ZOGO_CLOUD_MAX_AGE_MANIFEST_SECONDS",
    "max_age_config_seconds": "ZOGO_CLOUD_MAX_AGE_CONFIG_SECONDS",
    "max_age_scan_seconds": "ZOGO_CLOUD_MAX_AGE_SCAN_SECONDS",
    "max_age_secret_seconds": "ZOGO_CLOUD_MAX_AGE_SECRET_SECONDS",
    "model_profile": "ZOGO_CLOUD_MODEL_PROFILE",
    "agent_cost_budget_micro_usd": "ZOGO_CLOUD_AGENT_COST_BUDGET_MICRO_USD",
    "secret_fingerprint_key": "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY",
    "storage_max_object_bytes": "ZOGO_STORAGE_MAX_OBJECT_BYTES",
    "approval_ttl_seconds": "ZOGO_APPROVAL_TTL_SECONDS_CLOUD",
}

_DEFAULTS: dict[str, object] = {
    "env": "local",
    "credential_refs": (),
    "issue_credential_ref": None,
    "issue_credential_attested": False,
    "git_api_base_url": "https://api.github.com",
    "git_timeout_seconds": 20,
    "max_files": 5000,
    "max_file_bytes": 1_048_576,
    "max_repo_bytes": 52_428_800,
    "max_scan_results": 10_000,
    "max_path_length": 6,
    "max_paths": 100,
    "forecast_horizon_days": 30,
    "max_age_metadata_seconds": 86_400,
    "max_age_manifest_seconds": 604_800,
    "max_age_config_seconds": 604_800,
    "max_age_scan_seconds": 604_800,
    "max_age_secret_seconds": 604_800,
    "model_profile": None,
    "agent_cost_budget_micro_usd": 500_000,
    "storage_max_object_bytes": 26_214_400,
    "approval_ttl_seconds": 900,
}


def load_cloud_settings(environ: Mapping[str, str] = os.environ) -> CloudSettings:
    """Load Cloud settings and log each invalid variable name without its value."""
    data: dict[str, object] = dict(_DEFAULTS)
    invalid: set[str] = set()
    field_variables = dict(_FIELD_ENV)

    for field, variable in _FIELD_ENV.items():
        raw = environ.get(variable)
        if field == "approval_ttl_seconds" and (raw is None or raw == ""):
            global_ttl = environ.get("ZOGO_APPROVAL_TTL_SECONDS")
            if global_ttl:
                variable = "ZOGO_APPROVAL_TTL_SECONDS"
                raw = global_ttl
                field_variables[field] = variable
        if raw is None or raw == "":
            continue
        if field in {
            "git_timeout_seconds",
            "max_files",
            "max_file_bytes",
            "max_repo_bytes",
            "max_scan_results",
            "max_path_length",
            "max_paths",
            "forecast_horizon_days",
            "max_age_metadata_seconds",
            "max_age_manifest_seconds",
            "max_age_config_seconds",
            "max_age_scan_seconds",
            "max_age_secret_seconds",
            "agent_cost_budget_micro_usd",
            "storage_max_object_bytes",
            "approval_ttl_seconds",
        }:
            try:
                data[field] = int(raw)
            except ValueError:
                invalid.add(variable)
        elif field == "credential_refs":
            data[field] = tuple(item.strip() for item in raw.split(",") if item.strip())
        elif field == "issue_credential_attested":
            if raw.lower() not in {"true", "false"}:
                invalid.add(variable)
            else:
                data[field] = raw.lower() == "true"
        elif field == "secret_fingerprint_key":
            data[field] = SecretStr(raw)
        elif field == "model_profile" or field == "issue_credential_ref":
            data[field] = raw
        else:
            data[field] = raw

    try:
        settings = CloudSettings.model_validate(data)
    except ValidationError as error:
        for issue in error.errors(include_input=False):
            field = str(issue["loc"][0]) if issue["loc"] else "settings"
            invalid.add(field_variables.get(field, "CloudSettings"))
        settings = None

    for variable in sorted(invalid):
        logger.error("invalid_cloud_setting variable=%s", variable)
    if invalid:
        raise CloudSettingsError(sorted(invalid)) from None
    if settings is None:
        raise CloudSettingsError(["CloudSettings"])
    return settings


def create_cloud_redactor(environ: Mapping[str, str] = os.environ) -> Redactor:
    """Create the platform Redactor with the fingerprint key registered as a secret value."""
    return Redactor(env=environ)
