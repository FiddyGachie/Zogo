"""Model profile loading, endpoint rules and process-status storage."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from .errors import ModelGatewayError

logger = logging.getLogger(__name__)

PROFILES_FILE_ENV = "ZOGO_MODEL_PROFILES_FILE"
_LOCAL_ENVS = frozenset({"local", "test"})
_LOCAL_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1"})
_FORBIDDEN_KEYS = frozenset({"model_id", "api_key", "secret", "password", "token"})
_DEFAULT_ENDPOINT_ENVS: dict[str, tuple[str, str]] = {
    "fireworks": ("ZOGO_FIREWORKS_BASE_URL", "ZOGO_FIREWORKS_API_KEY"),
    "openai_compatible": ("ZOGO_OPENAI_COMPAT_BASE_URL", "ZOGO_OPENAI_COMPAT_API_KEY"),
}


class ProfileConfigError(ValueError):
    """Profile file problem. The message never contains profile values."""


def is_endpoint_url_allowed(url: str, zogo_env: str) -> bool:
    """Deterministic endpoint rule (R17.5).

    ``https://`` with a host is accepted in every environment. ``http://`` is accepted
    only for ``localhost`` and ``127.0.0.1`` when ``zogo_env`` is ``local`` or ``test``.
    Embedded credentials, whitespace and any other scheme are rejected.
    """
    if not url or any(ch.isspace() for ch in url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises ValueError on a malformed port
    except ValueError:
        return False
    if not host or parts.username is not None or parts.password is not None:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and zogo_env in _LOCAL_ENVS and host in _LOCAL_HTTP_HOSTS


def validate_endpoint_url(url: str, zogo_env: str) -> str:
    """Return ``url`` if allowed, otherwise raise ``provider_not_enabled``."""
    if not is_endpoint_url_allowed(url, zogo_env):
        raise ModelGatewayError("provider_not_enabled")
    return url


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    profile_id: str = Field(min_length=1)
    provider_id: Literal["fake", "fireworks", "openai_compatible"]
    model_id_env: str = Field(pattern=r"^ZOGO_[A-Z0-9_]+$")
    max_output_tokens: int = Field(ge=1)
    temperature: float = Field(ge=0, le=2)
    required_features: frozenset[Literal["structured_output", "tool_calling"]] = frozenset()
    price_in_micro_usd_per_1k_tokens: int = Field(ge=0)
    price_out_micro_usd_per_1k_tokens: int = Field(ge=0)
    request_timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=10000)
    fallback_profile_id: str | None = None
    base_url_env: str | None = Field(default=None, pattern=r"^ZOGO_[A-Z0-9_]+$")
    api_key_env: str | None = Field(default=None, pattern=r"^ZOGO_[A-Z0-9_]+$")


class ResolvedProfileEnv(BaseModel):
    """Environment values a profile needs. The credential is a ``SecretStr``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: str | None = None
    base_url: str | None = None
    api_key: SecretStr | None = None


class ProfileStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["enabled", "disabled"]
    disabled_reason: (
        Literal[
            "endpoint_unreachable",
            "insecure_endpoint",
            "auth_rejected",
            "model_not_found",
            "feature_unsupported",
            "usage_missing",
            "check_not_run",
        ]
        | None
    ) = None
    checked_at: datetime | None = None


class ProfileRegistry:
    def __init__(self, profiles: dict[str, ModelProfile] | None = None) -> None:
        self.profiles = profiles or {}
        self.statuses: dict[str, ProfileStatus] = {}

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> ProfileRegistry:
        file_path = Path(path)
        if not file_path.is_file():
            raise FileNotFoundError("model profiles file not found")
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ProfileConfigError("model profiles file is not valid JSON") from None
        if not isinstance(data, dict) or not isinstance(data.get("profiles"), list):
            raise ProfileConfigError("invalid model profiles file")
        cls._reject_secret_keys(data)
        profiles: dict[str, ModelProfile] = {}
        for index, item in enumerate(data["profiles"]):
            try:
                profile = ModelProfile.model_validate(item)
            except ValidationError as error:
                fields = ",".join(
                    ".".join(str(part) for part in err["loc"]) or "<root>" for err in error.errors()
                )
                raise ProfileConfigError(
                    f"invalid model profile at index {index}: fields {fields}"
                ) from None
            if profile.profile_id in profiles:
                raise ProfileConfigError(f"duplicate profile_id at index {index}")
            profiles[profile.profile_id] = profile
        return cls(profiles)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ProfileRegistry:
        """Load the file named by ``ZOGO_MODEL_PROFILES_FILE`` (R17.1)."""
        env = os.environ if environ is None else environ
        path = env.get(PROFILES_FILE_ENV)
        if not path:
            logger.warning("model profiles file variable unset: %s", PROFILES_FILE_ENV)
            raise ProfileConfigError(f"{PROFILES_FILE_ENV} is not set")
        return cls.load(path)

    @staticmethod
    def _reject_secret_keys(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in _FORBIDDEN_KEYS:
                    raise ProfileConfigError("model profile contains forbidden secret key")
                ProfileRegistry._reject_secret_keys(item)
        elif isinstance(value, list):
            for item in value:
                ProfileRegistry._reject_secret_keys(item)

    def resolve_env(
        self, profile_id: str, environ: Mapping[str, str] | None = None
    ) -> ResolvedProfileEnv:
        """Read model id, endpoint and credential for a profile (R17.4, R17.5, R17.16).

        Raises ``provider_not_enabled`` for an unset variable or a disallowed URL and
        logs only the variable name.
        """
        env = os.environ if environ is None else environ
        profile = self.get(profile_id)
        if profile.provider_id == "fake":
            return ResolvedProfileEnv(model_id=env.get(profile.model_id_env) or None)
        default_base, default_key = _DEFAULT_ENDPOINT_ENVS[profile.provider_id]
        base_name = profile.base_url_env or default_base
        key_name = profile.api_key_env or default_key
        model_id = self._require(env, profile.profile_id, profile.model_id_env)
        base_url = self._require(env, profile.profile_id, base_name)
        api_key = self._require(env, profile.profile_id, key_name)
        if not is_endpoint_url_allowed(base_url, env.get("ZOGO_ENV", "local")):
            logger.warning(
                "model profile endpoint rejected: profile=%s variable=%s",
                profile.profile_id,
                base_name,
            )
            raise ModelGatewayError("provider_not_enabled")
        return ResolvedProfileEnv(model_id=model_id, base_url=base_url, api_key=SecretStr(api_key))

    @staticmethod
    def _require(env: Mapping[str, str], profile_id: str, name: str) -> str:
        value = env.get(name)
        if not value:
            logger.warning("model profile variable unset: profile=%s variable=%s", profile_id, name)
            raise ModelGatewayError("provider_not_enabled")
        return value

    def get(self, profile_id: str) -> ModelProfile:
        if profile_id not in self.profiles:
            raise ModelGatewayError("provider_not_enabled")
        return self.profiles[profile_id]

    def status(self, profile_id: str) -> ProfileStatus:
        return self.statuses.get(
            profile_id, ProfileStatus(status="disabled", disabled_reason="check_not_run")
        )

    def set_status(self, profile_id: str, status: ProfileStatus) -> None:
        self.statuses[profile_id] = status
