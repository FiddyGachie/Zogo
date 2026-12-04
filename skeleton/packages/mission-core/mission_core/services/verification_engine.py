"""Verification: pure aggregation plus the rule-running engine (R18).

``aggregate`` and ``check_result`` are pure. ``VerificationService`` implements the runner's
``VerifierPort``: for a mission in ``verifying`` it runs every rule of the ``mission_required_rule``
snapshot that has no persisted check yet, persists one ``verification_check`` per rule, then
decides M10, M11 or M12 from the **persisted** checks, which is exactly what the database trigger
``trg_mission_succeeded_guard`` reads. ``verification_check`` is insert-only, so the first recorded
result of a rule is final and a repeated verification never overwrites it.

``VerificationContext`` carries only the expected state, the target reference and the tenant and
app scope. It has no model narrative and no ``provider_response`` (R18.10).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

from mission_core.services.runner_ports import (
    CheckRecord,
    CheckStatus,
    MissionView,
    VerificationOutcome,
)

Decision = Literal["M10", "M11", "M12"]
DEFAULT_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class VerificationRuleResult:
    rule_id: str
    required: bool
    observed: object
    expected: object
    skipped: bool = False
    reason: str | None = None
    evidence_observed: bool = False


def check_result(rule: VerificationRuleResult) -> CheckStatus:
    if rule.skipped:
        return "skipped"
    if rule.observed == rule.expected and rule.evidence_observed:
        return "passed"
    return "failed"


def decide(statuses: Sequence[tuple[bool, CheckStatus | None]]) -> Decision:
    """M11 if a required check failed, M10 if every required check passed, else M12.

    ``None`` is a rule without a persisted check. With no required rule at all the result is M12,
    so an empty snapshot can never succeed (R18.13).
    """

    required = [status for is_required, status in statuses if is_required]
    if "failed" in required:
        return "M11"
    if required and all(status == "passed" for status in required):
        return "M10"
    return "M12"


def aggregate(results: list[VerificationRuleResult]) -> Decision:
    return decide([(result.required, check_result(result)) for result in results])


# ---------------------------------------------------------------------------- engine


@dataclass(frozen=True)
class RuleSpec:
    """One row of the ``mission_required_rule`` snapshot (required and optional rules)."""

    rule_id: str
    required: bool
    verifier: str
    expected: object


@dataclass(frozen=True)
class VerificationContext:
    """Everything a Verifier may see (R18.10). No narrative, no provider response."""

    tenant_id: UUID
    app_id: str
    mission_id: UUID
    rule_id: str
    expected: object
    target_ref: str | None = None


@dataclass(frozen=True)
class VerifierResult:
    observed: object = None
    evidence_ids: tuple[UUID, ...] = ()
    skipped_reason: str | None = None  # set when a prerequisite is missing


class Verifier(Protocol):
    async def verify(self, ctx: VerificationContext) -> VerifierResult: ...


class VerificationStore(Protocol):
    """Scoped (and, in the worker, lease-fenced) persistence for one mission's checks."""

    def load_rules(self, mission_id: UUID) -> list[RuleSpec]: ...

    def load_checks(self, mission_id: UUID) -> dict[str, CheckRecord]: ...

    def evidence_labels(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> dict[UUID, str]:
        """Labels of the given Evidence_Items that belong to this mission, tenant and app."""
        ...

    def save_checks(self, mission_id: UUID, checks: Sequence[CheckRecord]) -> None:
        """Insert one row per check; an existing ``(mission, rule)`` row is left untouched."""
        ...


def _target_ref(expected: object) -> str | None:
    if isinstance(expected, dict):
        value = expected.get("target_ref")
        return value if isinstance(value, str) else None
    return None


@dataclass
class VerificationService:
    """``VerifierPort`` over a store and a registry of Verifiers by name."""

    store: VerificationStore
    verifiers: Mapping[str, Verifier] = field(default_factory=dict)
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    async def verify(self, mission: MissionView) -> VerificationOutcome:
        rules = self.store.load_rules(mission.mission_id)
        existing = self.store.load_checks(mission.mission_id)
        fresh = [
            await self._run_rule(mission, rule) for rule in rules if rule.rule_id not in existing
        ]
        if fresh:
            self.store.save_checks(mission.mission_id, fresh)
        persisted = self.store.load_checks(mission.mission_id)
        checks = tuple(persisted[r.rule_id] for r in rules if r.rule_id in persisted)
        decision = decide(
            [
                (r.required, persisted[r.rule_id].result if r.rule_id in persisted else None)
                for r in rules
            ]
        )
        return VerificationOutcome(
            every_required_passed=decision == "M10",
            any_required_failed=decision == "M11",
            required_check_incomplete=decision == "M12",
            checks=checks,
        )

    async def _run_rule(self, mission: MissionView, rule: RuleSpec) -> CheckRecord:
        def skipped(reason: str) -> CheckRecord:
            return CheckRecord(rule.rule_id, rule.required, "skipped", rule.expected, None, reason)

        verifier = self.verifiers.get(rule.verifier)
        if verifier is None:
            return skipped("verifier_not_registered")
        ctx = VerificationContext(
            tenant_id=mission.tenant_id,
            app_id=mission.app_id,
            mission_id=mission.mission_id,
            rule_id=rule.rule_id,
            expected=rule.expected,
            target_ref=_target_ref(rule.expected),
        )
        try:
            result = await asyncio.wait_for(verifier.verify(ctx), timeout=self.timeout_seconds)
        except TimeoutError:
            return skipped("verifier_timeout")
        except Exception as error:  # noqa: BLE001 - any verifier fault is a skipped check
            return skipped(f"verifier_error:{type(error).__name__}")
        if result.skipped_reason:
            return skipped(result.skipped_reason)
        if result.observed is None:
            return skipped("no_observation")
        labels = self.store.evidence_labels(mission.mission_id, result.evidence_ids)
        linked = tuple(e for e in dict.fromkeys(result.evidence_ids) if e in labels)
        status = check_result(
            VerificationRuleResult(
                rule.rule_id,
                rule.required,
                result.observed,
                rule.expected,
                evidence_observed=any(labels[e] == "observed" for e in linked),
            )
        )
        reason = None
        if status == "failed" and result.observed == rule.expected:
            reason = "no_observed_evidence"
        return CheckRecord(
            rule.rule_id, rule.required, status, rule.expected, result.observed, reason, linked
        )
