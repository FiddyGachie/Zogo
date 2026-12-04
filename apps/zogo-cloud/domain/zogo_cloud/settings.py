"""Validated, secret-safe settings for the ZOGO Cloud application."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import logging
import os
import re
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePath
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator
from zogo_observability.redaction import Redactor

logger = logging.getLogger(__name__)

GITLAB_COM_LABEL = "gitlab-com"
GITLAB_COM_BASE_URL = "https://gitlab.com"
MAX_GITLAB_INSTANCES = 10
_LOCAL_ENVIRONMENTS = frozenset({"local", "test"})
_LABEL_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
_CREDENTIAL_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_DNS_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
ZIP_WORK_DIR_NAME = "zogo-cloud-zip"


def effective_zip_work_dir(configured: str) -> Path:
    """Return the ZIP work directory: the configured path or the OS temporary default (R33.8)."""
    return Path(configured) if configured else Path(tempfile.gettempdir()) / ZIP_WORK_DIR_NAME


def _zip_work_dir_is_allowed(configured: str, local_checkout_root: str | None) -> bool:
    """R33.8: absolute, outside any Git working tree and the checkout root, not world-writable."""
    if configured and not PurePath(configured).is_absolute():
        return False
    target = effective_zip_work_dir(configured)
    resolved = target.resolve(strict=False)
    if target.exists() and not target.is_dir():
        return False
    # The OS temporary directory is the specified default, so the Git working tree search stops
    # there for a path inside it (a home directory kept under Git must not block the default).
    temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
    candidates = [resolved, *resolved.parents]
    if resolved == temp_root or resolved.is_relative_to(temp_root):
        candidates = [item for item in candidates if item.is_relative_to(temp_root)]
    if any((item / ".git").exists() for item in candidates):
        return False
    if local_checkout_root:
        root = Path(local_checkout_root).resolve(strict=False)
        if resolved == root or resolved.is_relative_to(root):
            return False
    if os.name == "posix" and target.exists():
        mode = target.stat().st_mode
        if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
            return False
    return True


class CloudSettingsError(ValueError):
    """Names invalid settings without including any provided values."""

    def __init__(self, variables: list[str]) -> None:
        self.variables = tuple(sorted(set(variables)))
        super().__init__("invalid Cloud settings: " + ", ".join(self.variables))


class GitlabInstance(BaseModel):
    """One entry of the GitLab_Instance_Allowlist."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str
    base_url: str


class CredentialBinding(BaseModel):
    """A Credential_Ref bound to one provider (and, for gitlab, one instance label)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    provider: Literal["github", "gitlab"]
    instance: str | None = None


def _normalise_gitlab_base_url(value: str, env: str) -> str:
    """Validate one GitLab base URL (R27.1) and return it without a trailing slash."""
    local = env in _LOCAL_ENVIRONMENTS
    if not value or "?" in value or "#" in value or any(ch.isspace() for ch in value):
        raise ValueError("invalid GitLab base URL")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("invalid GitLab base URL") from None
    host = parts.hostname
    if (
        parts.scheme not in {"http", "https"}
        or not host
        or "@" in parts.netloc
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("invalid GitLab base URL")
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if is_ip:
        if not (local and parts.scheme == "http" and host == "127.0.0.1"):
            raise ValueError("GitLab base URL host must be a DNS name")
    else:
        labels = host.split(".")
        if (
            len(host) > 253
            or any(not _DNS_LABEL_RE.match(item) for item in labels)
            or labels[-1].isdigit()
        ):
            raise ValueError("invalid GitLab host")
        if host == "localhost" and not local:
            raise ValueError("localhost is not allowed")
    if parts.scheme == "http" and not (local and host in {"localhost", "127.0.0.1"}):
        raise ValueError("GitLab base URL must use https")
    path = parts.path[:-1] if parts.path.endswith("/") else parts.path
    for segment in path.split("/")[1:] if path else []:
        if segment in {".", ".."} or not _PATH_SEGMENT_RE.match(segment):
            raise ValueError("invalid GitLab path prefix")
    port_text = f":{port}" if port is not None else ""
    return f"{parts.scheme}://{host}{port_text}{path}"


def parse_gitlab_base_urls(raw: str, env: str) -> tuple[GitlabInstance, ...]:
    """Parse ``ZOGO_CLOUD_GITLAB_BASE_URLS``; raises ValueError without echoing the input."""
    if not raw.strip():
        return ()
    entries = raw.split(",")
    if len(entries) > MAX_GITLAB_INSTANCES:
        raise ValueError("too many GitLab instances")
    instances: list[GitlabInstance] = []
    seen: set[str] = set()
    for entry in entries:
        label, separator, url = entry.strip().partition("=")
        if not separator or not _LABEL_RE.match(label):
            raise ValueError("invalid GitLab instance entry")
        if label == GITLAB_COM_LABEL or label in seen:
            raise ValueError("reserved or duplicate GitLab instance label")
        seen.add(label)
        instances.append(GitlabInstance(label=label, base_url=_normalise_gitlab_base_url(url, env)))
    return tuple(instances)


def parse_credential_bindings(
    raw: str, gitlab_labels: frozenset[str] | None = None
) -> tuple[CredentialBinding, ...]:
    """Parse ``NAME``, ``NAME=github`` and ``NAME=gitlab/{label}`` entries (R24.7).

    ``gitlab_labels`` is the set of known labels (including ``gitlab-com``); ``None`` skips the
    existence check.
    """
    if not raw.strip():
        return ()
    bindings: list[CredentialBinding] = []
    seen: set[str] = set()
    for entry in raw.split(","):
        name, separator, suffix = entry.strip().partition("=")
        if not _CREDENTIAL_NAME_RE.match(name) or name in seen:
            raise ValueError("invalid or duplicate credential reference")
        seen.add(name)
        if not separator or suffix == "github":
            bindings.append(CredentialBinding(name=name, provider="github"))
        elif suffix.startswith("gitlab/"):
            label = suffix[len("gitlab/") :]
            if not _LABEL_RE.match(label) or (
                gitlab_labels is not None and label not in gitlab_labels
            ):
                raise ValueError("invalid credential binding")
            bindings.append(CredentialBinding(name=name, provider="gitlab", instance=label))
        else:
            raise ValueError("invalid credential binding")
    return tuple(bindings)


class CloudSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    env: str = "local"
    gitlab_instances: tuple[GitlabInstance, ...] = ()
    credential_bindings: tuple[CredentialBinding, ...] = ()
    issue_credential_ref: str | None = None
    issue_credential_attested: bool = False
    git_api_base_url: str = "https://api.github.com"
    git_timeout_seconds: int = Field(default=20, ge=1, le=120)
    git_operation_deadline_seconds: int = Field(default=120, ge=10, le=900)
    git_max_pages: int = Field(default=200, ge=1, le=1000)
    git_max_response_bytes: int = Field(default=16_777_216, ge=1_048_576, le=67_108_864)
    git_marker_search_pages: int = Field(default=5, ge=1, le=20)
    local_checkout_root: str | None = None
    local_checkout_max_depth: int = Field(default=32, ge=4, le=64)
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
    zip_enabled: bool = True
    zip_max_bytes: int = Field(default=26_214_400, ge=1024, le=104_857_600, validate_default=True)
    zip_max_entries: int = Field(default=20_000, ge=10, le=100_000)
    zip_max_uncompressed_bytes: int = Field(default=209_715_200, ge=1_048_576, le=1_073_741_824)
    zip_max_ratio: int = Field(default=100, ge=2, le=1000)
    zip_max_depth: int = Field(default=24, ge=4, le=64)
    zip_unpack_timeout_seconds: int = Field(default=60, ge=5, le=600)
    zip_work_dir: str = Field(default="", validate_default=True)
    zip_retention_days: int = Field(default=7, ge=1, le=90)
    zip_temp_max_age_minutes: int = Field(default=120, ge=10, le=1440)
    zip_tenant_quota_bytes: int = Field(default=524_288_000, ge=1_048_576, le=10_737_418_240)
    analysis_enabled: bool = False
    analyser_home: str = Field(default="", validate_default=True)
    analysis_require_kernel_sandbox: bool = True
    analysis_timeout_seconds: int = Field(default=300, ge=10, le=1800)
    analysis_max_cpu_seconds: int = Field(default=240, ge=10, le=1800)
    analysis_max_memory_mb: int = Field(default=1024, ge=256, le=8192)
    analysis_max_output_bytes: int = Field(default=8_388_608, ge=65_536, le=67_108_864)
    analysis_max_processes: int = Field(default=4, ge=1, le=16)
    analysis_max_packages: int = Field(default=3000, ge=10, le=20_000)
    analysis_max_network_bytes: int = Field(default=33_554_432, ge=1_048_576, le=268_435_456)
    analysis_max_requests: int = Field(default=6000, ge=10, le=50_000)
    analysis_max_concurrent: int = Field(default=1, ge=1, le=4)
    max_age_analysis_seconds: int = Field(default=86_400, ge=3600, le=2_592_000)

    @field_validator("env")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        if value not in {"local", "test", "staging", "production"}:
            raise ValueError("unsupported deployment environment")
        return value

    @field_validator("gitlab_instances")
    @classmethod
    def validate_gitlab_instances(
        cls, values: tuple[GitlabInstance, ...], info: object
    ) -> tuple[GitlabInstance, ...]:
        env = getattr(info, "data", {}).get("env", "production")
        labels = [item.label for item in values]
        if (
            len(values) > MAX_GITLAB_INSTANCES
            or len(set(labels)) != len(labels)
            or any(not _LABEL_RE.match(label) or label == GITLAB_COM_LABEL for label in labels)
        ):
            raise ValueError("invalid GitLab instance allowlist")
        for item in values:
            if _normalise_gitlab_base_url(item.base_url, env) != item.base_url:
                raise ValueError("invalid GitLab base URL")
        return values

    @field_validator("credential_bindings")
    @classmethod
    def validate_credential_bindings(
        cls, values: tuple[CredentialBinding, ...], info: object
    ) -> tuple[CredentialBinding, ...]:
        instances = getattr(info, "data", {}).get("gitlab_instances", ())
        labels = {GITLAB_COM_LABEL, *(item.label for item in instances)}
        names = [item.name for item in values]
        if len(set(names)) != len(names) or any(
            not _CREDENTIAL_NAME_RE.match(name) for name in names
        ):
            raise ValueError("invalid credential reference")
        for item in values:
            if item.provider == "github" and item.instance is not None:
                raise ValueError("invalid credential binding")
            if item.provider == "gitlab" and item.instance not in labels:
                raise ValueError("credential binding names an unknown GitLab instance")
        return values

    @field_validator("local_checkout_root")
    @classmethod
    def validate_local_checkout_root(cls, value: str | None, info: object) -> str | None:
        if value is None:
            return None
        env = getattr(info, "data", {}).get("env", "production")
        if env not in _LOCAL_ENVIRONMENTS or not PurePath(value).is_absolute():
            raise ValueError("local checkout root is not allowed")
        return value

    @field_validator("zip_max_bytes")
    @classmethod
    def validate_zip_max_bytes(cls, value: int, info: object) -> int:
        storage_limit = getattr(info, "data", {}).get("storage_max_object_bytes")
        if storage_limit is not None and value > storage_limit:
            raise ValueError("ZIP size limit exceeds the storage object limit")
        return value

    @field_validator("zip_work_dir")
    @classmethod
    def validate_zip_work_dir(cls, value: str, info: object) -> str:
        data = getattr(info, "data", {})
        if not _zip_work_dir_is_allowed(value, data.get("local_checkout_root")):
            raise ValueError("ZIP work directory is not allowed")
        return value

    @field_validator("analyser_home")
    @classmethod
    def validate_analyser_home(cls, value: str, info: object) -> str:
        if value and not PurePath(value).is_absolute():
            raise ValueError("analyser home must be absolute")
        if getattr(info, "data", {}).get("analysis_enabled") and (
            not value or not os.path.isdir(value)
        ):
            raise ValueError("analysis requires an existing analyser home")
        return value

    @field_validator("analysis_require_kernel_sandbox")
    @classmethod
    def validate_kernel_sandbox(cls, value: bool, info: object) -> bool:
        env = getattr(info, "data", {}).get("env", "production")
        if not value and env not in _LOCAL_ENVIRONMENTS:
            raise ValueError("kernel sandbox is required outside local and test")
        return value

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
    def credential_refs(self) -> tuple[str, ...]:
        """Names of every configured Credential_Ref, in configuration order."""
        return tuple(item.name for item in self.credential_bindings)

    def is_credential_bound(self, name: str, provider: str, instance: str | None = None) -> bool:
        """True only for an exact binding; any mismatch answers like an unlisted reference."""
        return any(
            item.name == name and item.provider == provider and item.instance == instance
            for item in self.credential_bindings
        )

    def gitlab_base_url(self, label: str) -> str | None:
        """Resolve a GitLab Provider_Base_URL from a label stored on a connection."""
        if label == GITLAB_COM_LABEL:
            return GITLAB_COM_BASE_URL
        for item in self.gitlab_instances:
            if item.label == label:
                return item.base_url
        return None

    @property
    def fingerprint_key_bytes(self) -> bytes:
        """Return decoded key bytes only for the in-process detector."""
        return base64.b64decode(self.secret_fingerprint_key.get_secret_value(), validate=True)


_FIELD_ENV = {
    "env": "ZOGO_ENV",
    "gitlab_instances": "ZOGO_CLOUD_GITLAB_BASE_URLS",
    "credential_bindings": "ZOGO_CLOUD_CREDENTIAL_REFS",
    "issue_credential_ref": "ZOGO_CLOUD_ISSUE_CREDENTIAL_REF",
    "issue_credential_attested": "ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED",
    "git_api_base_url": "ZOGO_CLOUD_GIT_API_BASE_URL",
    "git_timeout_seconds": "ZOGO_CLOUD_GIT_TIMEOUT_SECONDS",
    "git_operation_deadline_seconds": "ZOGO_CLOUD_GIT_OPERATION_DEADLINE_SECONDS",
    "git_max_pages": "ZOGO_CLOUD_GIT_MAX_PAGES",
    "git_max_response_bytes": "ZOGO_CLOUD_GIT_MAX_RESPONSE_BYTES",
    "git_marker_search_pages": "ZOGO_CLOUD_GIT_MARKER_SEARCH_PAGES",
    "local_checkout_root": "ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT",
    "local_checkout_max_depth": "ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH",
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
    "zip_enabled": "ZOGO_CLOUD_ZIP_ENABLED",
    "zip_max_bytes": "ZOGO_CLOUD_ZIP_MAX_BYTES",
    "zip_max_entries": "ZOGO_CLOUD_ZIP_MAX_ENTRIES",
    "zip_max_uncompressed_bytes": "ZOGO_CLOUD_ZIP_MAX_UNCOMPRESSED_BYTES",
    "zip_max_ratio": "ZOGO_CLOUD_ZIP_MAX_RATIO",
    "zip_max_depth": "ZOGO_CLOUD_ZIP_MAX_DEPTH",
    "zip_unpack_timeout_seconds": "ZOGO_CLOUD_ZIP_UNPACK_TIMEOUT_SECONDS",
    "zip_work_dir": "ZOGO_CLOUD_ZIP_WORK_DIR",
    "zip_retention_days": "ZOGO_CLOUD_ZIP_RETENTION_DAYS",
    "zip_temp_max_age_minutes": "ZOGO_CLOUD_ZIP_TEMP_MAX_AGE_MINUTES",
    "zip_tenant_quota_bytes": "ZOGO_CLOUD_ZIP_TENANT_QUOTA_BYTES",
    "analysis_enabled": "ZOGO_CLOUD_ANALYSIS_ENABLED",
    "analyser_home": "ZOGO_CLOUD_ANALYSER_HOME",
    "analysis_require_kernel_sandbox": "ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX",
    "analysis_timeout_seconds": "ZOGO_CLOUD_ANALYSIS_TIMEOUT_SECONDS",
    "analysis_max_cpu_seconds": "ZOGO_CLOUD_ANALYSIS_MAX_CPU_SECONDS",
    "analysis_max_memory_mb": "ZOGO_CLOUD_ANALYSIS_MAX_MEMORY_MB",
    "analysis_max_output_bytes": "ZOGO_CLOUD_ANALYSIS_MAX_OUTPUT_BYTES",
    "analysis_max_processes": "ZOGO_CLOUD_ANALYSIS_MAX_PROCESSES",
    "analysis_max_packages": "ZOGO_CLOUD_ANALYSIS_MAX_PACKAGES",
    "analysis_max_network_bytes": "ZOGO_CLOUD_ANALYSIS_MAX_NETWORK_BYTES",
    "analysis_max_requests": "ZOGO_CLOUD_ANALYSIS_MAX_REQUESTS",
    "analysis_max_concurrent": "ZOGO_CLOUD_ANALYSIS_MAX_CONCURRENT",
    "max_age_analysis_seconds": "ZOGO_CLOUD_MAX_AGE_ANALYSIS_SECONDS",
}

_DEFAULTS: dict[str, object] = {
    "env": "local",
    "gitlab_instances": (),
    "credential_bindings": (),
    "issue_credential_ref": None,
    "issue_credential_attested": False,
    "git_api_base_url": "https://api.github.com",
    "git_timeout_seconds": 20,
    "git_operation_deadline_seconds": 120,
    "git_max_pages": 200,
    "git_max_response_bytes": 16_777_216,
    "git_marker_search_pages": 5,
    "local_checkout_root": None,
    "local_checkout_max_depth": 32,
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
    "zip_enabled": True,
    "analysis_enabled": False,
    "analysis_require_kernel_sandbox": True,
}

_BOOL_FIELDS = frozenset(
    {
        "issue_credential_attested",
        "zip_enabled",
        "analysis_enabled",
        "analysis_require_kernel_sandbox",
    }
)

_INT_FIELDS = frozenset(
    {
        "git_timeout_seconds",
        "git_operation_deadline_seconds",
        "git_max_pages",
        "git_max_response_bytes",
        "git_marker_search_pages",
        "local_checkout_max_depth",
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
        "zip_max_bytes",
        "zip_max_entries",
        "zip_max_uncompressed_bytes",
        "zip_max_ratio",
        "zip_max_depth",
        "zip_unpack_timeout_seconds",
        "zip_retention_days",
        "zip_temp_max_age_minutes",
        "zip_tenant_quota_bytes",
        "analysis_timeout_seconds",
        "analysis_max_cpu_seconds",
        "analysis_max_memory_mb",
        "analysis_max_output_bytes",
        "analysis_max_processes",
        "analysis_max_packages",
        "analysis_max_network_bytes",
        "analysis_max_requests",
        "analysis_max_concurrent",
        "max_age_analysis_seconds",
    }
)


def load_cloud_settings(environ: Mapping[str, str] = os.environ) -> CloudSettings:
    """Load Cloud settings and log each invalid variable name without its value."""
    data: dict[str, object] = dict(_DEFAULTS)
    invalid: set[str] = set()
    field_variables = dict(_FIELD_ENV)
    gitlab_ok = True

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
        if field in _INT_FIELDS:
            try:
                data[field] = int(raw)
            except ValueError:
                invalid.add(variable)
        elif field == "gitlab_instances":
            # Unknown environments are validated as strictly as production.
            try:
                data[field] = parse_gitlab_base_urls(raw, str(environ.get("ZOGO_ENV") or "local"))
            except ValueError:
                invalid.add(variable)
                gitlab_ok = False
        elif field == "credential_bindings":
            continue  # parsed after the allowlist is known
        elif field == "local_checkout_root":
            data[field] = raw
            if not os.path.isdir(raw):
                invalid.add(variable)
        elif field in _BOOL_FIELDS:
            if raw.lower() not in {"true", "false"}:
                invalid.add(variable)
            else:
                data[field] = raw.lower() == "true"
        elif field == "secret_fingerprint_key":
            data[field] = SecretStr(raw)
        else:
            data[field] = raw

    refs_raw = environ.get("ZOGO_CLOUD_CREDENTIAL_REFS")
    if refs_raw and gitlab_ok:
        instances = data["gitlab_instances"]
        labels = frozenset(
            {GITLAB_COM_LABEL, *(item.label for item in instances)}  # type: ignore[attr-defined]
        )
        try:
            data["credential_bindings"] = parse_credential_bindings(refs_raw, labels)
        except ValueError:
            invalid.add("ZOGO_CLOUD_CREDENTIAL_REFS")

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
