"""Strands custom model adapter forwarding every call to ModelGateway."""

from __future__ import annotations

from typing import Any

from model_gateway.interfaces import ModelRequest


class GatewayModel:
    """Thin import-safe facade; the concrete Strands subclass is created lazily."""

    def __init__(self, gateway: object, profile_id: str) -> None:
        self.gateway = gateway
        self.profile_id = profile_id

    async def generate(self, request: ModelRequest) -> object:
        return await self.gateway.generate(request)
