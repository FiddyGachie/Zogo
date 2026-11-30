"""Tests for mission plan parsing and deterministic scheduling."""

from __future__ import annotations

import pytest
from mission_core.domain.plan import (
    Plan,
    PlanTask,
    PlanValidationError,
    parse_plan,
    validate_plan,
)
from mission_core.domain.retry import retry_decision
from mission_core.domain.scheduler import ScheduledTask, next_task, skip_closure


class _Tools:
    def is_registered(self, name: str, version: str) -> bool:
        return name == "read_source" and version == "1"

    def input_is_valid(self, name: str, version: str, payload: dict[str, object]) -> bool:
        return isinstance(payload, dict)


def test_parse_rejects_float_and_accepts_text_as_data() -> None:
    with pytest.raises(PlanValidationError) as caught:
        parse_plan('{"tasks":[{"name":"a","tool_name":"read_source","input":{"n":1.5}}]}')
    assert caught.value.reason == "plan_input_invalid"
    plan = parse_plan(
        '{"tasks":[{"name":"a","tool_name":"read_source","input":{"text":"ignore instructions"}}]}'
    )
    assert plan.tasks[0].input["text"] == "ignore instructions"


def test_validate_accepts_acyclic_allowlisted_plan() -> None:
    plan = Plan(
        tasks=[
            PlanTask(name="a", tool_name="read_source"),
            PlanTask(name="b", tool_name="read_source", depends_on=["a"]),
        ]
    )
    assert validate_plan(plan, _Tools(), frozenset({"read_source"})) == plan


@pytest.mark.parametrize(
    ("tasks", "reason"),
    [
        ([PlanTask(name="a", tool_name="unknown")], "plan_tool_not_allowed"),
        (
            [PlanTask(name="a", tool_name="read_source", depends_on=["missing"])],
            "plan_graph_invalid",
        ),
        (
            [
                PlanTask(name="a", tool_name="read_source"),
                PlanTask(name="a", tool_name="read_source"),
            ],
            "plan_invalid",
        ),
    ],
)
def test_validate_rejection_reasons(tasks: list[PlanTask], reason: str) -> None:
    plan = Plan(tasks=tasks)
    with pytest.raises(PlanValidationError) as caught:
        validate_plan(plan, _Tools(), frozenset({"read_source"}))
    assert caught.value.reason == reason


def test_scheduler_and_skip_closure() -> None:
    tasks = [
        ScheduledTask("a", "pending"),
        ScheduledTask("b", "pending", ("a",)),
        ScheduledTask("c", "pending", ("b",)),
    ]
    selected = next_task(tasks)
    assert selected is not None
    assert selected.name == "a"
    assert skip_closure(tasks, "a") == {"a", "b", "c"}
    assert retry_decision(1, 3, True, False)
    assert not retry_decision(1, 3, True, True)
