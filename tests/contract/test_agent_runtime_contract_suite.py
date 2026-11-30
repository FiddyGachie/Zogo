"""Contract parity harness for deterministic agent runtimes."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from agent_runtime.run.cancel import CancelToken
from agent_runtime.runtime import AgentResult, FakeRuntime
from agent_runtime.schemas.request_result import AgentRequest, RuntimeContext


@pytest.mark.parametrize("runtime_factory", [lambda: FakeRuntime()])
def test_runtime_contract_input_validation(runtime_factory: object) -> None:
    runtime = runtime_factory()  # type: ignore[operator]
    request = AgentRequest(
        agent_id="contract_agent",
        agent_version="1.0.0",
        runtime_context=RuntimeContext(
            tenant_id=uuid4(),
            app_id="cloud",
            mission_id=uuid4(),
            task_id=uuid4(),
            actor_issuer="zogo-local",
            actor_subject="contract",
            actor_role="owner",
            correlation_id="corr-contract",
        ),
        input={},
        mission_token_budget_remaining=200000,
        cancellation=CancelToken(),
    )
    result = asyncio.run(runtime.execute(request))
    assert isinstance(result, AgentResult)
    assert result.outcome in {"completed", "failed", "timeout", "schema_invalid"}
