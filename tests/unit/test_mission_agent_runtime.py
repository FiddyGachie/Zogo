"""Minimal mission agent-runtime tests."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from agent_runtime.run.cancel import CancelToken
from agent_runtime.runtime import AgentRequest, AgentResult, FakeRuntime
from agent_runtime.schemas.request_result import RuntimeContext
from model_gateway.interfaces import Usage


def test_fake_runtime_keeps_instructions_and_untrusted_content_separate() -> None:
    run_id = uuid4()
    runtime = FakeRuntime(
        [
            AgentResult(
                run_id=run_id,
                outcome="completed",
                output={"tasks": []},
                usage=Usage(
                    tokens_in=0,
                    tokens_out=0,
                    cost_micro_usd=0,
                    usage_source="estimated",
                ),
                steps=0,
                tool_calls=0,
                repair_attempts=0,
                model_profile_used="fake",
            )
        ]
    )
    mission_id = uuid4()
    task_id = uuid4()
    request = AgentRequest(
        agent_id="investigator",
        agent_version="1.0.0",
        runtime_context=RuntimeContext(
            tenant_id=uuid4(),
            app_id="cloud",
            mission_id=mission_id,
            task_id=task_id,
            actor_issuer="zogo-local",
            actor_subject="alice",
            actor_role="owner",
            correlation_id="test-correlation",
        ),
        input={"objective": "investigate"},
        untrusted_blocks=[],
        mission_token_budget_remaining=200000,
        cancellation=CancelToken(),
    )
    result = asyncio.run(runtime.execute(request))
    assert runtime.inputs == [request]
    assert request.input == {"objective": "investigate"}
    assert request.untrusted_blocks == []
    assert getattr(result, "state", None) is None
