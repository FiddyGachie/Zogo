"""Shared model gateway contract cases using the deterministic fake."""

from __future__ import annotations

import asyncio
import os

import pytest
from model_gateway.errors import ModelGatewayError
from model_gateway.fake import FakeModelGateway
from model_gateway.interfaces import ModelMessage, ModelRequest


def test_plain_and_rate_limited_cases_have_closed_error_surface() -> None:
    plain = FakeModelGateway([("text", "plain")])
    request = ModelRequest(
        profile_id="fake",
        messages=[ModelMessage(role="user", content="hello")],
        max_output_tokens=16,
        temperature=0,
        correlation_id="corr-contract",
    )
    response = asyncio.run(plain.generate(request))
    assert response.finish_reason == "stop"

    limited = FakeModelGateway([ModelGatewayError("model_rate_limited", True)])
    try:
        asyncio.run(limited.generate(request))
    except ModelGatewayError as error:
        assert error.code == "model_rate_limited"
    else:
        raise AssertionError("fake gateway did not raise model_rate_limited")


def test_live_provider_subset_is_explicitly_gated() -> None:
    if os.getenv("ZOGO_LIVE_PROVIDER_TESTS") != "1":
        pytest.skip("live provider subset skipped: ZOGO_LIVE_PROVIDER_TESTS is not 1")
    if not os.getenv("ZOGO_FIREWORKS_API_KEY") and not os.getenv("ZOGO_OPENAI_COMPAT_API_KEY"):
        pytest.skip("live provider subset skipped: no live provider credentials are set")
