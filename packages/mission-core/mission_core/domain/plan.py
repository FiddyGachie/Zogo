"""Pure mission plan parsing and validation."""

from __future__ import annotations

import json
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from .canonical import _reject_floats
from .models import FloatInParametersError


class PlanTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=64)
    depends_on: list[str] = Field(default_factory=list)
    tool_name: str = Field(min_length=1, max_length=128)
    tool_version: str = Field(default="1", min_length=1, max_length=64)
    input: dict[str, object] = Field(default_factory=dict)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tasks: list[PlanTask]


class ToolLookup(Protocol):
    def is_registered(self, name: str, version: str) -> bool: ...

    def input_is_valid(self, name: str, version: str, payload: dict[str, object]) -> bool: ...


class PlanValidationError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def parse_plan(text: str, max_bytes: int = 65536) -> Plan:
    if len(text.encode("utf-8")) > max_bytes:
        raise PlanValidationError("plan_invalid")
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PlanValidationError("plan_invalid") from exc
    try:
        plan = Plan.model_validate(value)
    except Exception as exc:
        raise PlanValidationError("plan_invalid") from exc
    for task in plan.tasks:
        try:
            _reject_floats(task.input)
        except FloatInParametersError as exc:
            raise PlanValidationError("plan_input_invalid") from exc
    return plan


def validate_plan(
    plan: Plan,
    tools: ToolLookup,
    mission_allowlist: frozenset[str],
    max_tasks: int = 25,
    max_depth: int = 6,
) -> Plan:
    if len(plan.tasks) > max_tasks:
        raise PlanValidationError("plan_too_many_tasks")

    names = [task.name for task in plan.tasks]
    if len(names) != len(set(names)):
        raise PlanValidationError("plan_invalid")

    known = set(names)
    indegree: dict[str, int] = {name: 0 for name in names}
    children: dict[str, list[str]] = {name: [] for name in names}
    depths: dict[str, int] = {}
    for task in plan.tasks:
        indegree[task.name] = len(task.depends_on)
        for dependency in task.depends_on:
            if dependency not in known:
                raise PlanValidationError("plan_graph_invalid")
            children[dependency].append(task.name)

    ready = [name for name, degree in indegree.items() if degree == 0]
    visited = 0
    queue = list(ready)
    while queue:
        name = queue.pop(0)
        visited += 1
        depth = depths.get(name, 0)
        depths[name] = depth
        for child in children[name]:
            indegree[child] -= 1
            depths[child] = max(depths.get(child, 0), depth + 1)
            if indegree[child] == 0:
                queue.append(child)
    if visited != len(names):
        raise PlanValidationError("plan_graph_invalid")
    if max(depths.values(), default=0) > max_depth:
        raise PlanValidationError("plan_too_deep")

    for task in plan.tasks:
        if task.tool_name not in mission_allowlist:
            raise PlanValidationError("plan_tool_not_allowed")
        if not tools.is_registered(task.tool_name, task.tool_version):
            raise PlanValidationError("plan_tool_not_allowed")
        if not tools.input_is_valid(task.tool_name, task.tool_version, task.input):
            raise PlanValidationError("plan_input_invalid")
    return plan


def plan_from_rows(rows: list[dict[str, object]]) -> Plan:
    tasks: list[PlanTask] = []
    for row in rows:
        depends = row.get("depends_on", [])
        if not isinstance(depends, list):
            depends = []
        raw_input = row.get("input", {})
        input_value: dict[str, object] = raw_input if isinstance(raw_input, dict) else {}
        tasks.append(
            PlanTask(
                name=str(row["name"]),
                depends_on=[str(item) for item in depends],
                tool_name=str(row["tool_name"]),
                tool_version=str(row.get("tool_version", "1")),
                input=input_value,
            )
        )
    return Plan(tasks=tasks)
