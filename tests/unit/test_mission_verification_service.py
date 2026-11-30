"""VerificationService, runner wiring, report data and the API/worker assembly (task 11.4).

Fakes only: no database, no .env. The database trigger is covered by the integration tests.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.models import MissionState
from mission_core.domain.report import ReportCheck, ReportSnapshot, build_report
from mission_core.repositories import verification_store
from mission_core.services.runner_ports import CheckRecord, MissionView, VerificationOutcome
from mission_core.services.verification_engine import (
    RuleSpec,
    VerificationContext,
    VerificationService,
    VerifierResult,
    decide,
)

TENANT = uuid4()
MISSION = uuid4()
OBSERVED_ID = uuid4()
REPORTED_ID = uuid4()


def _mission() -> MissionView:
    return MissionView(
        mission_id=MISSION,
        tenant_id=TENANT,
        app_id="cloud",
        mission_type="t",
        objective="o",
        state=MissionState.VERIFYING,
        version=3,
        deadline_at=datetime(2030, 1, 1, tzinfo=UTC),
        correlation_id="corr",
    )


class FakeStore:
    def __init__(self, rules: list[RuleSpec], labels: dict[UUID, str] | None = None) -> None:
        self.rules = rules
        self.labels = labels or {OBSERVED_ID: "observed", REPORTED_ID: "reported"}
        self.checks: dict[str, CheckRecord] = {}
        self.drop: set[str] = set()  # rules whose check is lost between save and reload

    def load_rules(self, mission_id: UUID) -> list[RuleSpec]:
        return list(self.rules)

    def load_checks(self, mission_id: UUID) -> dict[str, CheckRecord]:
        return dict(self.checks)

    def evidence_labels(self, mission_id: UUID, evidence_ids: Sequence[UUID]) -> dict[UUID, str]:
        return {e: self.labels[e] for e in evidence_ids if e in self.labels}

    def save_checks(self, mission_id: UUID, checks: Sequence[CheckRecord]) -> None:
        for check in checks:
            if check.rule_id not in self.drop:
                self.checks.setdefault(check.rule_id, check)  # insert-only, first one wins


class Fixed:
    def __init__(self, result: VerifierResult | Exception | None = None) -> None:
        self.result = result
        self.contexts: list[VerificationContext] = []

    async def verify(self, ctx: VerificationContext) -> VerifierResult:
        self.contexts.append(ctx)
        if isinstance(self.result, Exception):
            raise self.result
        assert self.result is not None
        return self.result


class Slow:
    async def verify(self, ctx: VerificationContext) -> VerifierResult:
        await asyncio.sleep(5)
        return VerifierResult(observed="ok", evidence_ids=(OBSERVED_ID,))


GOOD = VerifierResult(observed="ok", evidence_ids=(OBSERVED_ID,))
WRONG = VerifierResult(observed="bad", evidence_ids=(OBSERVED_ID,))


def _rule(rule_id: str, required: bool = True, verifier: str = "v") -> RuleSpec:
    return RuleSpec(rule_id, required, verifier, "ok")


def _verify(
    store: FakeStore, verifiers: dict[str, Any], timeout: float = 5.0
) -> VerificationOutcome:
    service = VerificationService(store, verifiers, timeout_seconds=timeout)
    return asyncio.run(service.verify(_mission()))


def test_every_required_rule_passed_means_m10_and_one_check_per_rule() -> None:
    store = FakeStore([_rule("r1"), _rule("r2", required=False, verifier="w")])
    outcome = _verify(store, {"v": Fixed(GOOD), "w": Fixed(WRONG)})
    assert outcome.every_required_passed and not outcome.any_required_failed
    assert {c.rule_id: c.result for c in outcome.checks} == {"r1": "passed", "r2": "failed"}
    assert set(store.checks) == {"r1", "r2"}  # optional failure is recorded, not decisive


def test_failed_required_check_wins_over_passed_and_skipped() -> None:
    store = FakeStore([_rule("r1"), _rule("r2", verifier="w"), _rule("r3", verifier="x")])
    outcome = _verify(store, {"v": Fixed(GOOD), "w": Fixed(WRONG), "x": Fixed(RuntimeError("x"))})
    assert outcome.any_required_failed and not outcome.every_required_passed
    assert not outcome.required_check_incomplete


@pytest.mark.parametrize(
    ("verifiers", "reason"),
    [
        ({}, "verifier_not_registered"),
        ({"v": Fixed(RuntimeError("secret detail"))}, "verifier_error:RuntimeError"),
        ({"v": Fixed(VerifierResult(skipped_reason="no_prerequisite"))}, "no_prerequisite"),
        ({"v": Fixed(VerifierResult())}, "no_observation"),
    ],
)
def test_skipped_required_check_prevents_success(verifiers: dict[str, Any], reason: str) -> None:
    store = FakeStore([_rule("r1")])
    outcome = _verify(store, verifiers)
    assert outcome.required_check_incomplete
    assert not outcome.every_required_passed and not outcome.any_required_failed
    assert store.checks["r1"].result == "skipped"
    assert store.checks["r1"].reason == reason  # non-empty, and the error message is not stored


def test_timeout_is_skipped_with_a_reason() -> None:
    store = FakeStore([_rule("r1")])
    outcome = _verify(store, {"v": Slow()}, timeout=0.05)
    assert outcome.required_check_incomplete
    assert store.checks["r1"].reason == "verifier_timeout"


def test_missing_required_check_prevents_success() -> None:
    store = FakeStore([_rule("r1"), _rule("r2", verifier="w")])
    store.drop.add("r2")  # no verification_check row exists for r2
    outcome = _verify(store, {"v": Fixed(GOOD), "w": Fixed(GOOD)})
    assert outcome.required_check_incomplete and not outcome.every_required_passed
    assert [c.rule_id for c in outcome.checks] == ["r1"]


def test_empty_snapshot_never_succeeds() -> None:
    outcome = _verify(FakeStore([]), {})
    assert outcome.required_check_incomplete and not outcome.every_required_passed


def test_only_optional_rules_never_succeed() -> None:
    outcome = _verify(FakeStore([_rule("r1", required=False)]), {"v": Fixed(GOOD)})
    assert outcome.required_check_incomplete and not outcome.every_required_passed


def test_equal_state_without_observed_evidence_is_not_passed() -> None:
    for evidence in ((), (REPORTED_ID,), (uuid4(),)):  # none, wrong label, foreign id
        store = FakeStore([_rule("r1")])
        outcome = _verify(store, {"v": Fixed(VerifierResult("ok", evidence))})
        assert outcome.any_required_failed
        assert store.checks["r1"].reason == "no_observed_evidence"
    foreign = FakeStore([_rule("r1")])
    _verify(foreign, {"v": Fixed(VerifierResult("ok", (OBSERVED_ID, uuid4())))})
    assert foreign.checks["r1"].evidence_ids == (OBSERVED_ID,)  # unknown ids are not linked


def test_existing_checks_are_not_rerun_or_overwritten() -> None:
    store = FakeStore([_rule("r1")])
    first = Fixed(GOOD)
    _verify(store, {"v": first})
    second = Fixed(WRONG)
    outcome = _verify(store, {"v": second})
    assert second.contexts == [] and outcome.every_required_passed


def test_verifier_context_has_only_expected_target_and_scope() -> None:
    store = FakeStore([RuleSpec("r1", True, "v", {"target_ref": "repo/x", "n": 1})])
    verifier = Fixed(VerifierResult({"target_ref": "repo/x", "n": 1}, (OBSERVED_ID,)))
    assert _verify(store, {"v": verifier}).every_required_passed
    ctx = verifier.contexts[0]
    assert set(vars(ctx)) == {
        "tenant_id",
        "app_id",
        "mission_id",
        "rule_id",
        "expected",
        "target_ref",
    }
    assert ctx.target_ref == "repo/x" and ctx.tenant_id == TENANT and ctx.app_id == "cloud"


@pytest.mark.parametrize("required_statuses", [("passed", "passed"), ("passed", None)])
def test_decide_matches_the_transition_table(required_statuses: tuple[str | None, ...]) -> None:
    statuses: Any = [(True, s) for s in required_statuses] + [(False, "failed")]
    expected = "M10" if None not in required_statuses else "M12"
    assert decide(statuses) == expected
    assert decide([(True, "failed"), (True, None)]) == "M11"
    assert decide([(True, "skipped"), (True, "passed")]) == "M12"


# ---- report and runner ------------------------------------------------------------------


def test_report_includes_checks_with_required_flags() -> None:
    report = build_report(
        ReportSnapshot(
            mission_id="m",
            state="failed",
            objective="o",
            findings=(),
            evidence={},
            checks=(
                ReportCheck("r1", True, "passed", None, ("e1",)),
                ReportCheck("r2", False, "skipped", "verifier_timeout"),
            ),
        )
    )
    assert report["verification_checks"] == [
        {
            "rule_id": "r1",
            "required": True,
            "result": "passed",
            "reason": None,
            "evidence_ids": ["e1"],
        },
        {
            "rule_id": "r2",
            "required": False,
            "result": "skipped",
            "reason": "verifier_timeout",
            "evidence_ids": [],
        },
    ]


def test_runner_records_checks_event_and_a_model_cannot_assert_success() -> None:
    from tests.unit.test_mission_worker_runner_loop import Rig, _plan

    checks = (CheckRecord("r1", True, "skipped", reason="verifier_timeout"),)

    class Port:
        async def verify(self, mission: MissionView) -> VerificationOutcome:
            return VerificationOutcome(required_check_incomplete=True, checks=checks)

    rig = Rig(results=[_plan(("a", "cloud_repo_read", []))], verifier=Port())  # type: ignore[arg-type]
    assert rig.run().state is MissionState.NEEDS_ATTENTION
    events = [p for t, p in rig.store.events if t == "verification_completed"]
    assert events and events[0]["checks"][0]["result"] == "skipped"  # type: ignore[index]
    assert rig.store.transitions[-1] == ("M12", "needs_attention", "verification_incomplete")


# ---- assembly ---------------------------------------------------------------------------


def test_worker_services_build_a_leased_verifier_per_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    from zogo_worker.production import build_shared_services

    seen: dict[str, Any] = {}

    def fake_store(engine: Any, tenant: UUID, app: str, claim: Any, **kw: Any) -> FakeStore:
        seen.update(engine=engine, tenant=tenant, app=app, claim=claim)
        return FakeStore([])

    import zogo_worker.production as production

    monkeypatch.setattr(production, "leased_verification_store", fake_store)
    settings: Any = SimpleNamespace(approval_ttl_seconds=900, verifier_timeout_seconds=7)
    services = build_shared_services(settings, owner="w1", environ={})
    assert services.verifier_for is not None
    claim: Any = SimpleNamespace(tenant_id=str(TENANT), app_id="cloud")
    verifier = services.verifier_for("ENGINE", claim)  # type: ignore[arg-type]
    assert isinstance(verifier, VerificationService)
    assert verifier.timeout_seconds == 7.0
    assert seen["engine"] == "ENGINE" and seen["claim"] is claim and seen["tenant"] == TENANT
    assert verification_store.SqlVerificationStore is not None


def test_api_wiring_sets_both_services_only_with_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    from zogo_api import mission_wiring

    bare: Any = SimpleNamespace(state=SimpleNamespace())
    mission_wiring.wire_mission_services(bare, None)
    assert not hasattr(bare.state, "mission_canceller")
    assert not hasattr(bare.state, "mission_reconciler")

    used: list[str] = []

    class Engines:
        def for_app(self, app_id: str) -> str:
            used.append(app_id)
            return f"engine-{app_id}"

    class Inner:
        def __init__(self, engine: str, service: object, **kw: Any) -> None:
            self.engine = engine

        def cancel(self, *args: Any) -> str:
            return self.engine

        def reconcile(self, *args: Any) -> str:
            return self.engine

    monkeypatch.setattr(mission_wiring, "SqlMissionCanceller", Inner)
    monkeypatch.setattr(mission_wiring, "SqlMissionReconciler", Inner)
    wired: Any = SimpleNamespace(state=SimpleNamespace())
    mission_wiring.wire_mission_services(wired, Engines())  # type: ignore[arg-type]
    assert (
        wired.state.mission_canceller.cancel(TENANT, "home", None, MISSION, None) == "engine-home"
    )
    assert wired.state.mission_reconciler.reconcile(TENANT, "cloud", None, MISSION, None) == (
        "engine-cloud"
    )
    assert used == ["home", "cloud"]
