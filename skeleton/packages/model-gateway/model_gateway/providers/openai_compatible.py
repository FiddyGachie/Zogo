"""Generic OpenAI-compatible adapter using profile-named environment variables."""

from __future__ import annotations

import os

from ..errors import ModelGatewayError
from ..interfaces import ModelRequest, ModelResponse
from ..profiles import ModelProfile
from .openai_wire import OpenAIWireClient


class OpenAICompatibleGateway:
    def __init__(self, profile: ModelProfile) -> None:
        self.profile = profile

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if not self.profile.base_url_env or not self.profile.api_key_env:
            raise ModelGatewayError("provider_not_enabled")
        base_url = os.getenv(self.profile.base_url_env)
        api_key = os.getenv(self.profile.api_key_env)
        model_id = os.getenv(self.profile.model_id_env)
        if not base_url or not api_key or not model_id:
            raise ModelGatewayError("provider_not_enabled")
        timeout = self.profile.request_timeout_seconds or 60
        return await OpenAIWireClient(base_url, api_key, timeout).generate(request, model_id)
