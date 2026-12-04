"""Deterministic mission task scheduling decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScheduledTask:
    name: str
    status: str
    depends_on: tuple[str, ...] = ()


def next_task(tasks: list[ScheduledTask], running_exists: bool = False) -> ScheduledTask | None:
    if running_exists:
        return None
    completed = {
        task.name for task in tasks if task.status in {"succeeded", "skipped", "cancelled"}
    }
    for task in tasks:
        if task.status == "pending" and all(
            dependency in completed for dependency in task.depends_on
        ):
            return task
    return None


def skip_closure(tasks: list[ScheduledTask], failed_name: str) -> set[str]:
    failed = {failed_name}
    changed = True
    names = {task.name: task for task in tasks}
    while changed:
        changed = False
        for task in tasks:
            if task.name not in failed and any(
                dependency in failed for dependency in task.depends_on
            ):
                if task.name in names:
                    failed.add(task.name)
                    changed = True
    return failed
