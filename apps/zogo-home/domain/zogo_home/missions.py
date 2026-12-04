"""Deterministic ZOGO Home mission planners."""

from __future__ import annotations

from typing import Literal


def plan_hazard_investigation(
    assessment_basis: Literal["deterministic", "ambiguous"],
) -> tuple[str, ...]:
    if assessment_basis == "ambiguous":
        return ("collect", "status", "investigate")
    return ("collect", "status")


def plan_containment(precheck_passed: bool, containment_applied: bool = False) -> tuple[str, ...]:
    tasks = ["precheck"]
    if precheck_passed:
        tasks.append("contain")
    if containment_applied:
        tasks.append("observe")
    return tuple(tasks)
