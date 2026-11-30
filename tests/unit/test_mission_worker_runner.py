"""Worker runner planning and scheduling tests."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from agent_runtime.runtime import AgentResult, FakeRuntime
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner
from model_gateway.interfaces import Usage


def test_worker_runner_requests_plan_separately_from_instructions() -> None:
    runtime = FakeRuntime(
        [
            AgentResult(
                run_id=uuid4(),
                outcome="completed",
                output={"tasks": [{"name": "read", "tool_name": "read_source", "input": {}}]},
                usage=Usage(tokens_in=0, tokens_out=0, cost_micro_usd=0, usage_source="estimated"),
                steps=0,
                tool_calls=0,
                repair_attempts=0,
                model_profile_used="fake",
            )
        ]
    )
    runner = WorkerRunner(runtime, object())
    claim = WorkerClaim("tenant", "cloud", "mission", "dispatch")
    tasks = asyncio.run(runner.plan(claim, "investigate"))
    assert [task.name for task in tasks] == ["read"]
    assert runtime.inputs[0].input == {"instructions": "investigate"}
    assert runtime.inputs[0].untrusted_blocks == []
