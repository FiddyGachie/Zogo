"""Model profile loading and process-status storage."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import ModelGatewayError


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
        if not file_path.exists():
            raise FileNotFoundError(str(file_path))
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "profiles" not in data:
            raise ValueError("invalid model profiles file")
        cls._reject_secret_keys(data)
        profiles = {
            item["profile_id"]: ModelProfile.model_validate(item)
            for item in data["profiles"]
            if isinstance(item, dict)
        }
        return cls(profiles)

    @staticmethod
    def _reject_secret_keys(value: object) -> None:
        forbidden = {"model_id", "api_key", "secret", "password", "token"}
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in forbidden:
                    raise ValueError("model profile contains forbidden secret key")
                ProfileRegistry._reject_secret_keys(item)
        elif isinstance(value, list):
            for item in value:
                ProfileRegistry._reject_secret_keys(item)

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
