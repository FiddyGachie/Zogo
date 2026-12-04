"""Fireworks OpenAI-compatible adapter."""

from __future__ import annotations

import os

from ..errors import ModelGatewayError
from ..interfaces import ModelRequest, ModelResponse
from ..profiles import ModelProfile
from .openai_wire import OpenAIWireClient


class FireworksGateway:
    def __init__(self, profile: ModelProfile) -> None:
        self.profile = profile

    async def generate(self, request: ModelRequest) -> ModelResponse:
        base_url = os.getenv("ZOGO_FIREWORKS_BASE_URL")
        api_key = os.getenv("ZOGO_FIREWORKS_API_KEY")
        model_id = os.getenv(self.profile.model_id_env)
        if not base_url or not api_key or not model_id:
            raise ModelGatewayError("provider_not_enabled")
        env = os.getenv("ZOGO_ENV", "local")
        if env in {"staging", "production"} and not base_url.startswith("https://"):
            raise ModelGatewayError("provider_not_enabled")
        timeout = self.profile.request_timeout_seconds or 60
        client = OpenAIWireClient(base_url, api_key, timeout)
        return await client.generate(request, model_id)
