"""Provider-neutral model gateway unit contract checks."""

from __future__ import annotations

import asyncio

from model_gateway.fake import FakeModelGateway
from model_gateway.interfaces import ModelMessage, ModelRequest
from model_gateway.usage import cost_micro_usd, estimate_tokens


def test_fake_gateway_records_requests_and_text_response() -> None:
    gateway = FakeModelGateway([("text", '{"status":"ok"}')])
    request = ModelRequest(
        profile_id="fake",
        messages=[ModelMessage(role="system", content="instructions")],
        max_output_tokens=16,
        temperature=0,
        correlation_id="corr-gateway",
    )
    response = asyncio.run(gateway.generate(request))
    assert response.content == '{"status":"ok"}'
    assert gateway.requests == [request]


def test_usage_arithmetic_is_deterministic_and_monotonic() -> None:
    assert estimate_tokens("abc") == 1
    assert cost_micro_usd(100, 50, 10, 30) == 3
    assert cost_micro_usd(101, 50, 10, 30) >= cost_micro_usd(100, 50, 10, 30)
