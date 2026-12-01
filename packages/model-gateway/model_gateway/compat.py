"""Provider compatibility probe and status cache."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .errors import ModelGatewayError
from .interfaces import ModelRequest
from .profiles import ModelProfile, ProfileRegistry, ProfileStatus


class ProviderCompatibilityCheck:
    def __init__(
        self,
        *,
        registry: ProfileRegistry,
        gateway: object,
        cache_path: str | os.PathLike[str] | None = None,
        ttl_seconds: int = 86400,
    ) -> None:
        self.registry = registry
        self.gateway = gateway
        self.cache_path = Path(cache_path) if cache_path else None
        self.ttl_seconds = ttl_seconds

    async def run(self, profile: ModelProfile) -> ProfileStatus:
        base_url_env = profile.base_url_env
        api_key_env = profile.api_key_env
        if profile.provider_id == "fireworks":
            base_url_env = base_url_env or "ZOGO_FIREWORKS_BASE_URL"
            api_key_env = api_key_env or "ZOGO_FIREWORKS_API_KEY"
        if base_url_env and not os.getenv(base_url_env):
            result = ProfileStatus(
                status="disabled",
                disabled_reason="endpoint_unreachable",
                checked_at=datetime.now(UTC),
            )
            self.registry.set_status(profile.profile_id, result)
            return result
        if api_key_env and not os.getenv(api_key_env):
            result = ProfileStatus(
                status="disabled", disabled_reason="auth_rejected", checked_at=datetime.now(UTC)
            )
            self.registry.set_status(profile.profile_id, result)
            return result
        model_id = os.getenv(profile.model_id_env)
        if not model_id:
            result = ProfileStatus(
                status="disabled", disabled_reason="model_not_found", checked_at=datetime.now(UTC)
            )
            self.registry.set_status(profile.profile_id, result)
            return result
        if base_url_env:
            base_url = os.getenv(base_url_env, "")
            if not base_url.startswith("https://"):
                if os.getenv("ZOGO_ENV", "local") not in {
                    "local",
                    "test",
                } or not base_url.startswith("http://"):
                    reason = "insecure_endpoint"
                    result = ProfileStatus(
                        status="disabled", disabled_reason=reason, checked_at=datetime.now(UTC)
                    )
                    self.registry.set_status(profile.profile_id, result)
                    return result
        request = ModelRequest(
            profile_id=profile.profile_id,
            messages=[{"role": "user", "content": "Compatibility probe"}],
            max_output_tokens=16,
            temperature=0.0,
            correlation_id="provider-compatibility",
        )
        try:
            await self.gateway.generate(request)
        except ModelGatewayError as error:
            reason = {
                "model_auth_failed": "auth_rejected",
                "model_unavailable": "endpoint_unreachable",
                "model_feature_unsupported": "feature_unsupported",
                "model_response_invalid": "usage_missing",
            }.get(error.code, "endpoint_unreachable")
            result = ProfileStatus(
                status="disabled", disabled_reason=reason, checked_at=datetime.now(UTC)
            )
            self.registry.set_status(profile.profile_id, result)
            return result
        result = ProfileStatus(status="enabled", checked_at=datetime.now(UTC))
        self.registry.set_status(profile.profile_id, result)
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps({"profiles": {profile.profile_id: result.model_dump(mode="json")}}),
                encoding="utf-8",
            )
        return result
