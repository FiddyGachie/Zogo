"""In-process metric instruments for mission execution."""

from __future__ import annotations

from opentelemetry import metrics

_meter = metrics.get_meter("zogo")
_mission_duration = _meter.create_histogram(
    "zogo_mission_duration_seconds",
    unit="s",
    description="Durable mission execution duration.",
)
_task_retries = _meter.create_counter(
    "zogo_task_retries_total",
    description="Number of task retries.",
)
_tool_errors = _meter.create_counter(
    "zogo_tool_errors_total",
    description="Number of tool invocation errors.",
)
_approvals = _meter.create_counter(
    "zogo_approvals_total",
    description="Approval decisions by status.",
)
_verification_failures = _meter.create_counter(
    "zogo_verification_failures_total",
    description="Required verification failures.",
)
_model_tokens = _meter.create_counter(
    "zogo_model_tokens_total",
    unit="{token}",
    description="Model input and output tokens.",
)
_agent_runs = _meter.create_counter(
    "zogo_agent_runs_total",
    description="Completed and failed agent runs.",
)
_agent_budget_exhausted = _meter.create_counter(
    "zogo_agent_budget_exhausted_total",
    description="Agent budget exhaustion events.",
)
_model_request_duration = _meter.create_histogram(
    "zogo_model_request_duration_seconds",
    unit="s",
    description="Model gateway request duration.",
)
_model_failures = _meter.create_counter(
    "zogo_model_failures_total",
    description="Model gateway failures.",
)
_tool_denied = _meter.create_counter(
    "zogo_tool_denied_total",
    description="Denied tool calls.",
)


def record_mission_duration(duration_seconds: float) -> None:
    _mission_duration.record(max(0.0, duration_seconds))


def record_task_retry(count: int = 1) -> None:
    _task_retries.add(max(0, count))


def record_tool_error(count: int = 1) -> None:
    _tool_errors.add(max(0, count))


def record_approval(status: str, count: int = 1) -> None:
    _approvals.add(max(0, count), {"status": status})


def record_verification_failure(count: int = 1) -> None:
    _verification_failures.add(max(0, count))


def record_model_tokens(tokens: int) -> None:
    _model_tokens.add(max(0, tokens))


def record_agent_run(agent_id: str, outcome: str, count: int = 1) -> None:
    _agent_runs.add(max(0, count), {"agent_id": agent_id, "outcome": outcome})


def record_agent_budget_exhausted(budget_kind: str, count: int = 1) -> None:
    _agent_budget_exhausted.add(max(0, count), {"budget_kind": budget_kind})


def record_model_request_duration(provider_id: str, duration_seconds: float) -> None:
    _model_request_duration.record(max(0.0, duration_seconds), {"provider_id": provider_id})


def record_model_failure(provider_id: str, code: str, count: int = 1) -> None:
    _model_failures.add(max(0, count), {"provider_id": provider_id, "code": code})


def record_tool_denied(tool_error_code: str, count: int = 1) -> None:
    _tool_denied.add(max(0, count), {"tool_error_code": tool_error_code})
