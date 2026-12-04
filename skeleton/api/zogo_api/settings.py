"""Typed, fail-closed settings for the API and the worker.

Requirements 2.3, 2.4, 2.6, 4.2, 4.8, 9.11, 16.1 and 16.3. Invalid configuration is reported per
variable name and never includes the offending value.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Literal, NoReturn

from platform_core.apps.naming import (
    MIN_SECRET_LENGTH,
    STRICT_ENVIRONMENTS,
    AppSettingIssue,
    validate_app_settings,
)
from pydantic import (
    BeforeValidator,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

LOCAL_ISSUER: Final = "zogo-local"
INSECURE_AUTH_MODE: Final = "insecure_auth_mode"
EXIT_CONFIG_ERROR: Final = 1

Environment = Literal["local", "test", "staging", "production"]
AuthMode = Literal["oidc", "local_test"]

_ENV_VAR: Final = "ZOGO_ENV"
_AUTH_VAR: Final = "ZOGO_AUTH_MODE"
_POLL_VAR: Final = "ZOGO_WORKER_POLL_INTERVAL_SECONDS"
_LEASE_VAR: Final = "ZOGO_WORKER_LEASE_SECONDS"
_ISSUER_VAR: Final = "ZOGO_OIDC_ISSUER"
_AUDIENCE_VAR: Final = "ZOGO_OIDC_AUDIENCE"

_logger = logging.getLogger("zogo_api.settings")


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


@dataclass(frozen=True)
class SettingIssue:
    """One invalid variable. ``message`` never contains the variable's value."""

    variable: str
    code: str
    message: str


class Settings(BaseSettings):
    """Platform settings. Per-app variables are validated by ``validate_app_settings``."""

    model_config = SettingsConfigDict(
        extra="ignore",
        frozen=True,
        case_sensitive=True,
        env_ignore_empty=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read only the explicit values given by ``load_settings`` (never ambient env/.env)."""
        return (init_settings,)

    # Core
    env: Annotated[Environment, Field(validation_alias="ZOGO_ENV")]
    auth_mode: Annotated[AuthMode, Field(validation_alias="ZOGO_AUTH_MODE")]

    # Database
    database_url: Annotated[SecretStr, Field(validation_alias="ZOGO_DATABASE_URL")]
    migration_database_url: Annotated[
        SecretStr | None, Field(validation_alias="ZOGO_MIGRATION_DATABASE_URL")
    ] = None
    test_database_url: Annotated[
        SecretStr | None, Field(validation_alias="ZOGO_TEST_DATABASE_URL")
    ] = None

    # OIDC
    oidc_issuer: Annotated[str | None, Field(validation_alias=_ISSUER_VAR)] = None
    oidc_audience: Annotated[str | None, Field(validation_alias=_AUDIENCE_VAR)] = None
    oidc_jwks_url: Annotated[str | None, Field(validation_alias="ZOGO_OIDC_JWKS_URL")] = None
    oidc_allowed_algs: Annotated[
        tuple[str, ...],
        NoDecode,
        BeforeValidator(_split_csv),
        Field(validation_alias="ZOGO_OIDC_ALLOWED_ALGS"),
    ] = ("RS256", "ES256")
    oidc_jwks_cache_seconds: Annotated[
        int, Field(validation_alias="ZOGO_OIDC_JWKS_CACHE_SECONDS", ge=1)
    ] = 3600

    # Storage (per-app credentials are named by platform_core.apps.naming)
    storage_endpoint: Annotated[str | None, Field(validation_alias="ZOGO_STORAGE_ENDPOINT")] = None
    storage_bucket: Annotated[str | None, Field(validation_alias="ZOGO_STORAGE_BUCKET")] = None
    storage_region: Annotated[str | None, Field(validation_alias="ZOGO_STORAGE_REGION")] = None
    storage_max_object_bytes: Annotated[
        int, Field(validation_alias="ZOGO_STORAGE_MAX_OBJECT_BYTES", ge=1)
    ] = 26214400
    storage_contract_endpoint: Annotated[
        str | None, Field(validation_alias="ZOGO_STORAGE_CONTRACT_ENDPOINT")
    ] = None

    # Worker
    worker_poll_interval_seconds: Annotated[int, Field(validation_alias=_POLL_VAR, ge=1, le=60)] = 5
    worker_lease_seconds: Annotated[int, Field(validation_alias=_LEASE_VAR, ge=10, le=900)] = 60

    # Mission engine
    mission_deadline_seconds: Annotated[
        int, Field(validation_alias="ZOGO_MISSION_DEADLINE_SECONDS", ge=60, le=86400)
    ] = 3600
    task_max_attempts: Annotated[
        int, Field(validation_alias="ZOGO_TASK_MAX_ATTEMPTS", ge=1, le=10)
    ] = 3
    plan_max_tasks: Annotated[int, Field(validation_alias="ZOGO_PLAN_MAX_TASKS", ge=1, le=100)] = 25
    plan_max_depth: Annotated[int, Field(validation_alias="ZOGO_PLAN_MAX_DEPTH", ge=1, le=20)] = 6
    plan_max_attempts: Annotated[
        int, Field(validation_alias="ZOGO_PLAN_MAX_ATTEMPTS", ge=1, le=5)
    ] = 2
    dispatch_max_attempts: Annotated[
        int, Field(validation_alias="ZOGO_DISPATCH_MAX_ATTEMPTS", ge=1, le=20)
    ] = 5
    approval_ttl_seconds: Annotated[
        int, Field(validation_alias="ZOGO_APPROVAL_TTL_SECONDS", ge=60, le=86400)
    ] = 900
    approval_ttl_seconds_home: Annotated[
        int, Field(validation_alias="ZOGO_APPROVAL_TTL_SECONDS_HOME", ge=60, le=86400)
    ] = 300
    home_action_provider: Annotated[
        Literal["simulator"], Field(validation_alias="ZOGO_HOME_ACTION_PROVIDER")
    ] = "simulator"
    home_accept_real_readings: Annotated[
        bool, Field(validation_alias="ZOGO_HOME_ACCEPT_REAL_READINGS")
    ] = False
    home_max_body_bytes: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_BODY_BYTES", ge=1024, le=1048576)
    ] = 65536
    home_max_batch_readings: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_BATCH_READINGS", ge=1, le=1000)
    ] = 100
    home_max_backfill_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_BACKFILL_SECONDS", ge=60, le=604800)
    ] = 3600
    home_future_skew_tolerate_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS", ge=0, le=3600)
    ] = 5
    home_future_skew_reject_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS", ge=1, le=86400)
    ] = 30
    home_rate_sensor_per_minute: Annotated[
        int, Field(validation_alias="ZOGO_HOME_RATE_SENSOR_PER_MINUTE", ge=1, le=100000)
    ] = 120
    home_rate_household_per_minute: Annotated[
        int, Field(validation_alias="ZOGO_HOME_RATE_HOUSEHOLD_PER_MINUTE", ge=1, le=100000)
    ] = 600
    home_offline_factor: Annotated[
        int, Field(validation_alias="ZOGO_HOME_OFFLINE_FACTOR", ge=2, le=10)
    ] = 3
    home_incident_cooldown_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_INCIDENT_COOLDOWN_SECONDS", ge=60, le=604800)
    ] = 300
    home_verify_settle_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_VERIFY_SETTLE_SECONDS", ge=0, le=3600)
    ] = 5
    home_verify_window_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_VERIFY_WINDOW_SECONDS", ge=1, le=86400)
    ] = 120
    home_verify_min_flow_readings: Annotated[
        int, Field(validation_alias="ZOGO_HOME_VERIFY_MIN_FLOW_READINGS", ge=1, le=100)
    ] = 3
    home_verify_min_position_readings: Annotated[
        int, Field(validation_alias="ZOGO_HOME_VERIFY_MIN_POSITION_READINGS", ge=1, le=100)
    ] = 2
    home_flow_stopped_max_l_per_min: Annotated[
        float, Field(validation_alias="ZOGO_HOME_FLOW_STOPPED_MAX_L_PER_MIN", ge=0, le=200)
    ] = 0.5
    home_max_age_water_leak_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_WATER_LEAK_SECONDS", ge=1, le=86400)
    ] = 120
    home_max_age_flow_rate_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_FLOW_RATE_SECONDS", ge=1, le=86400)
    ] = 120
    home_max_age_gas_lel_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_GAS_LEL_SECONDS", ge=1, le=86400)
    ] = 60
    home_max_age_gas_flow_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_GAS_FLOW_SECONDS", ge=1, le=86400)
    ] = 120
    home_max_age_smoke_obscuration_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_SMOKE_OBSCURATION_SECONDS", ge=1, le=86400)
    ] = 60
    home_max_age_temperature_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_TEMPERATURE_SECONDS", ge=1, le=86400)
    ] = 300
    home_max_age_valve_position_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_MAX_AGE_VALVE_POSITION_SECONDS", ge=1, le=86400)
    ] = 120
    home_observe_max_polls: Annotated[
        int, Field(validation_alias="ZOGO_HOME_OBSERVE_MAX_POLLS", ge=1, le=100)
    ] = 10
    home_sim_step_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_SIM_STEP_SECONDS", ge=1, le=3600)
    ] = 5
    home_reading_retention_days: Annotated[
        int, Field(validation_alias="ZOGO_HOME_READING_RETENTION_DAYS", ge=1, le=3650)
    ] = 30
    home_model_profile: Annotated[
        str, Field(validation_alias="ZOGO_HOME_MODEL_PROFILE", max_length=128)
    ] = ""
    home_sim_max_advance_seconds: Annotated[
        int, Field(validation_alias="ZOGO_HOME_SIM_MAX_ADVANCE_SECONDS", ge=1, le=604800)
    ] = 3600
    cancel_grace_seconds: Annotated[
        int, Field(validation_alias="ZOGO_CANCEL_GRACE_SECONDS", ge=10, le=3600)
    ] = 120
    terminal_hook_max_attempts: Annotated[
        int, Field(validation_alias="ZOGO_TERMINAL_HOOK_MAX_ATTEMPTS", ge=1, le=10)
    ] = 3
    max_active_missions_per_tenant: Annotated[
        int, Field(validation_alias="ZOGO_MAX_ACTIVE_MISSIONS_PER_TENANT", ge=1, le=1000)
    ] = 20
    mission_token_budget: Annotated[
        int, Field(validation_alias="ZOGO_MISSION_TOKEN_BUDGET", ge=1000, le=10000000)
    ] = 200000
    verifier_timeout_seconds: Annotated[
        int, Field(validation_alias="ZOGO_VERIFIER_TIMEOUT_SECONDS", ge=1, le=600)
    ] = 30

    # Agent runtime
    agent_max_repair_attempts: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_REPAIR_ATTEMPTS", ge=0, le=5)
    ] = 2
    agent_max_delegation_depth: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_DELEGATION_DEPTH", ge=0, le=3)
    ] = 1
    agent_max_delegated_calls: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_DELEGATED_CALLS", ge=0, le=10)
    ] = 3
    agent_max_denied_tool_calls: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_DENIED_TOOL_CALLS", ge=1, le=20)
    ] = 3
    agent_max_input_bytes: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_INPUT_BYTES", ge=1024, le=1048576)
    ] = 65536
    agent_max_untrusted_bytes: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_UNTRUSTED_BYTES", ge=1024, le=4194304)
    ] = 262144
    agent_max_output_bytes: Annotated[
        int, Field(validation_alias="ZOGO_AGENT_MAX_OUTPUT_BYTES", ge=1024, le=1048576)
    ] = 65536
    tool_timeout_seconds: Annotated[
        int, Field(validation_alias="ZOGO_TOOL_TIMEOUT_SECONDS", ge=1, le=600)
    ] = 30
    tool_max_output_bytes: Annotated[
        int, Field(validation_alias="ZOGO_TOOL_MAX_OUTPUT_BYTES", ge=1024, le=1048576)
    ] = 65536
    model_profiles_file: Annotated[str, Field(validation_alias="ZOGO_MODEL_PROFILES_FILE")] = (
        "config/model-profiles.json"
    )
    model_default_profile: Annotated[
        str | None, Field(validation_alias="ZOGO_MODEL_DEFAULT_PROFILE")
    ] = None
    model_request_timeout_seconds: Annotated[
        int, Field(validation_alias="ZOGO_MODEL_REQUEST_TIMEOUT_SECONDS", ge=1, le=600)
    ] = 60
    model_retry_budget: Annotated[
        int, Field(validation_alias="ZOGO_MODEL_RETRY_BUDGET", ge=0, le=5)
    ] = 2
    model_rate_limit_rpm: Annotated[
        int, Field(validation_alias="ZOGO_MODEL_RATE_LIMIT_RPM", ge=1, le=10000)
    ] = 60
    model_rate_limit_max_wait_seconds: Annotated[
        int, Field(validation_alias="ZOGO_MODEL_RATE_LIMIT_MAX_WAIT_SECONDS", ge=0, le=120)
    ] = 10
    provider_check_ttl_seconds: Annotated[
        int, Field(validation_alias="ZOGO_PROVIDER_CHECK_TTL_SECONDS", ge=60, le=604800)
    ] = 86400
    provider_check_timeout_seconds: Annotated[
        int, Field(validation_alias="ZOGO_PROVIDER_CHECK_TIMEOUT_SECONDS", ge=1, le=300)
    ] = 30
    mcp_enabled: Annotated[bool, Field(validation_alias="ZOGO_MCP_ENABLED")] = False
    mcp_servers: Annotated[
        tuple[str, ...],
        NoDecode,
        BeforeValidator(_split_csv),
        Field(validation_alias="ZOGO_MCP_SERVERS"),
    ] = ()
    fireworks_api_key: Annotated[
        SecretStr | None, Field(validation_alias="ZOGO_FIREWORKS_API_KEY")
    ] = None
    fireworks_base_url: Annotated[str | None, Field(validation_alias="ZOGO_FIREWORKS_BASE_URL")] = (
        None
    )
    openai_compat_api_key: Annotated[
        SecretStr | None, Field(validation_alias="ZOGO_OPENAI_COMPAT_API_KEY")
    ] = None
    openai_compat_base_url: Annotated[
        str | None, Field(validation_alias="ZOGO_OPENAI_COMPAT_BASE_URL")
    ] = None
    live_provider_tests: Annotated[
        int, Field(validation_alias="ZOGO_LIVE_PROVIDER_TESTS", ge=0, le=1)
    ] = 0

    # Observability
    otel_exporter_otlp_endpoint: Annotated[
        str | None, Field(validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    ] = None

    @field_validator("oidc_issuer")
    @classmethod
    def _issuer_is_not_local(cls, value: str | None) -> str | None:
        if value is not None and value.strip() == LOCAL_ISSUER:
            raise ValueError("must not equal the reserved local issuer")
        return value

    @field_validator("oidc_allowed_algs")
    @classmethod
    def _algs_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("must list at least one algorithm")
        for alg in value:
            upper = alg.upper()
            if upper == "NONE" or upper.startswith("HS"):
                raise ValueError("must not contain 'none' or an HMAC (HS*) algorithm")
        return value

    @field_validator("home_action_provider", mode="before")
    @classmethod
    def _home_provider_must_be_simulator(cls, value: object) -> object:
        """Requirement 11.2: only ``simulator`` is supported, reported as provider_not_supported."""
        if isinstance(value, str) and value != "simulator":
            raise PydanticCustomError(
                "provider_not_supported",
                "only 'simulator' is supported for the Home action provider",
            )
        return value

    @model_validator(mode="after")
    def _cross_field_checks(self) -> Settings:
        issues = self.cross_field_issues()
        if issues:
            raise ValidationError.from_exception_data(
                "Settings",
                [
                    InitErrorDetails(
                        type=PydanticCustomError(issue.code, issue.message),
                        loc=(issue.variable,),
                        input=None,
                    )
                    for issue in issues
                ],
            )
        return self

    def cross_field_issues(self) -> list[SettingIssue]:
        """Rules that involve more than one variable."""
        issues: list[SettingIssue] = []
        strict = self.env in STRICT_ENVIRONMENTS

        if strict and self.auth_mode == "local_test":
            issues.append(
                SettingIssue(
                    _AUTH_VAR,
                    INSECURE_AUTH_MODE,
                    f"local_test is not allowed when {_ENV_VAR} is staging or production",
                )
            )
        if self.auth_mode == "oidc":
            if not self.oidc_issuer:
                issues.append(
                    SettingIssue(_ISSUER_VAR, "missing", f"required when {_AUTH_VAR} is oidc")
                )
            if not self.oidc_audience:
                issues.append(
                    SettingIssue(_AUDIENCE_VAR, "missing", f"required when {_AUTH_VAR} is oidc")
                )
        if self.worker_lease_seconds <= 2 * self.worker_poll_interval_seconds:
            issues.append(
                SettingIssue(
                    _LEASE_VAR,
                    "invalid_lease",
                    f"{_LEASE_VAR} must be greater than 2 * {_POLL_VAR}",
                )
            )
        if self.home_future_skew_tolerate_seconds > self.home_future_skew_reject_seconds:
            issues.append(
                SettingIssue(
                    "ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS",
                    "invalid_skew",
                    "tolerate skew must be at most reject skew",
                )
            )
        if self.home_verify_settle_seconds >= self.home_verify_window_seconds:
            issues.append(
                SettingIssue(
                    "ZOGO_HOME_VERIFY_SETTLE_SECONDS",
                    "invalid_verify_window",
                    "settle seconds must be less than window seconds",
                )
            )
        if 300 > self.approval_ttl_seconds_home:
            issues.append(
                SettingIssue(
                    "ZOGO_APPROVAL_TTL_SECONDS_HOME",
                    "approval_ttl_mismatch",
                    "Home approval rule must not exceed Effective_Approval_TTL",
                )
            )
        if strict:
            if self.model_default_profile == "fake":
                issues.append(
                    SettingIssue(
                        "ZOGO_MODEL_DEFAULT_PROFILE",
                        "fake_provider_not_allowed",
                        "fake provider is not allowed in staging or production",
                    )
                )
            secrets: dict[str, SecretStr | None] = {
                "ZOGO_DATABASE_URL": self.database_url,
                "ZOGO_MIGRATION_DATABASE_URL": self.migration_database_url,
                "ZOGO_TEST_DATABASE_URL": self.test_database_url,
            }
            for variable, secret in secrets.items():
                if secret is not None and len(secret.get_secret_value()) < MIN_SECRET_LENGTH:
                    issues.append(
                        SettingIssue(
                            variable,
                            "too_short",
                            f"secret must be at least {MIN_SECRET_LENGTH} characters in {self.env}",
                        )
                    )
        return issues


_PREFIXES: Final = ("ZOGO_", "OTEL_EXPORTER_OTLP_ENDPOINT")


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build ``Settings`` from ``environ`` (default ``os.environ``) without reading ``.env``.

    Empty values count as unset. Raises ``pydantic.ValidationError``.
    """
    source = os.environ if environ is None else environ
    values = {k: v for k, v in source.items() if k.startswith(_PREFIXES) and v != ""}
    return Settings.model_validate(values)


def issues_from_validation_error(error: ValidationError) -> list[SettingIssue]:
    """Convert a ``ValidationError`` to one issue per variable, dropping every input value."""
    issues: list[SettingIssue] = []
    seen: set[tuple[str, str]] = set()
    for detail in error.errors(include_input=False, include_url=False, include_context=False):
        loc = detail["loc"]
        variable = str(loc[0]) if loc else "<settings>"
        code = detail["type"]
        if (variable, code) in seen:
            continue
        seen.add((variable, code))
        message = detail["msg"].removeprefix("Value error, ")
        issues.append(SettingIssue(variable, code, message))
    return issues


def report_issues_and_exit(
    issues: Iterable[SettingIssue | AppSettingIssue],
    logger: logging.Logger | None = None,
) -> NoReturn:
    """Log one record per invalid variable (name, code, message; no value) and exit non-zero."""
    log = logger or _logger
    for issue in issues:
        log.error(
            "invalid configuration variable %s [%s]: %s",
            issue.variable,
            issue.code,
            issue.message,
            extra={"variable": issue.variable, "error_code": issue.code},
        )
    sys.exit(EXIT_CONFIG_ERROR)


def load_settings_or_exit(
    environ: Mapping[str, str] | None = None,
    logger: logging.Logger | None = None,
) -> Settings:
    """Startup entry: return validated settings, or log per-variable errors and ``sys.exit(1)``.

    Call this before any network port is bound.
    """
    try:
        return load_settings(environ)
    except ValidationError as error:
        report_issues_and_exit(issues_from_validation_error(error), logger)


def validate_app_settings_or_exit(
    app_ids: Sequence[str],
    settings: Settings,
    environ: Mapping[str, str] | None = None,
    logger: logging.Logger | None = None,
) -> None:
    """Exit non-zero naming any missing per-app variable of the discovered apps (R9.11)."""
    source = os.environ if environ is None else environ
    issues = validate_app_settings(app_ids, source, env=settings.env)
    if issues:
        report_issues_and_exit(issues, logger)
