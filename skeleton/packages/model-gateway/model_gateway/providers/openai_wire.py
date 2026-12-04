"""Shared OpenAI-compatible HTTP wire mapping."""

from __future__ import annotations

import json
from typing import Any

import httpx

from ..errors import ModelGatewayError
from ..interfaces import ModelRequest, ModelResponse, ModelToolCall, Usage


class OpenAIWireClient:
    def __init__(self, base_url: str, api_key: str, timeout_seconds: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    async def generate(self, request: ModelRequest, model_id: str) -> ModelResponse:
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [message.model_dump(mode="json") for message in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }
        if request.tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in request.tools
            ]
        if request.response_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "zogo_output", "schema": request.response_schema},
            }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=payload,
                )
        except httpx.TimeoutException as error:
            raise ModelGatewayError("model_timeout", True) from error
        except httpx.RequestError as error:
            raise ModelGatewayError("model_unavailable", True) from error
        if response.status_code == 429:
            raise ModelGatewayError("model_rate_limited", True)
        if 500 <= response.status_code:
            raise ModelGatewayError("model_unavailable", True)
        if response.status_code in {401, 403}:
            raise ModelGatewayError("model_auth_failed", False)
        if response.status_code == 400:
            raise ModelGatewayError("model_request_invalid", False)
        if response.status_code != 200:
            raise ModelGatewayError("model_response_invalid", False)
        try:
            body = response.json()
            choice = body["choices"][0]
            message = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelGatewayError("model_response_invalid", False) from error
        tool_calls: list[ModelToolCall] = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except ValueError as error:
                raise ModelGatewayError("model_response_invalid", False) from error
            if not isinstance(arguments, dict):
                raise ModelGatewayError("model_response_invalid", False)
            tool_calls.append(
                ModelToolCall(
                    call_id=str(call.get("id") or f"call-{index}"),
                    name=str(function.get("name") or ""),
                    arguments=arguments,
                )
            )
        usage_body = body.get("usage") or {}
        input_tokens = usage_body.get("prompt_tokens")
        output_tokens = usage_body.get("completion_tokens")
        if isinstance(input_tokens, int) and isinstance(output_tokens, int):
            usage_source = "provider"
        else:
            usage_source = "estimated"
            input_tokens = sum(len(m.content.encode("utf-8")) // 3 + 1 for m in request.messages)
            output_tokens = len(str(message.get("content") or "").encode("utf-8")) // 3 + 1
        return ModelResponse(
            content=message.get("content"),
            parsed=None,
            tool_calls=tool_calls,
            finish_reason="tool_calls" if tool_calls else "stop",
            usage=Usage(
                tokens_in=max(0, int(input_tokens)),
                tokens_out=max(0, int(output_tokens)),
                cost_micro_usd=0,
                usage_source=usage_source,
            ),
            profile_id_used=request.profile_id,
            provider_request_id=str(body.get("id")) if body.get("id") is not None else None,
        )
