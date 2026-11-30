"""Poll loop, heartbeat, release rules and per-claim wiring (task 6.4). No database, no sleeping."""

from __future__ import annotations

import logging
import signal
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_runtime.runtime import FakeRuntime
from mission_core.domain.models import MissionState
from mission_core.registry.tools import ToolRegistry
from mission_core.repositories.dispatch import DispatchClaim, DueDispatch
from mission_core.services.fenced_tx import DispatchFencedTxProvider
from mission_core.services.runner_ports import (
    MissionView,
    RunnerSettings,
    RunResult,
    TaskRow,
)
from mission_core.services.worker_runner import WorkerClaim
from zogo_worker.assembler import SharedServices, SqlRunnerAssembler
from zogo_worker.main import build_poller, build_runtime, main
from zogo_worker.poller import (
    ClaimRunner,
    Heartbeat,
    Poller,
    ShutdownFlag,
    ToolBrokerDeps,
    heartbeat_interval_seconds,
    install_signal_handlers,
    validate_lease,
)

TENANT = uuid4()
APP = "cloud"


def _claim(epoch: int = 3, owner: str = "w1") -> DispatchClaim:
    return DispatchClaim(
        dispatch_id=str(uuid4()),
        mission_id=str(uuid4()),
        tenant_id=str(TENANT),
        app_id=APP,
        lease_epoch=epoch,
        lease_owner=owner,
        lease_expires_at=None,
    )


class FakeGateway:
    def __init__(self, due: list[DispatchClaim] | None = None, beat_ok: bool = True) -> None:
        self.pending = list(due or [])
        self.beat_ok = beat_ok
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.release_error = False
        self.claim_tenants: list[UUID] = []

    def due(self, app_id: str, limit: int) -> list[DueDispatch]:
        self.calls.append(("due", (app_id,)))
        return [DueDispatch(c.dispatch_id, c.mission_id, c.tenant_id) for c in self.pending]

    def claim(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, lease_seconds: int
    ) -> DispatchClaim | None:
        self.calls.append(("claim", (dispatch_id, owner, lease_seconds)))
        self.claim_tenants.append(tenant_id)
        for index, item in enumerate(self.pending):
            if item.dispatch_id == str(dispatch_id):
                self.pending.pop(index)
                return DispatchClaim(
                    item.dispatch_id,
                    item.mission_id,
                    item.tenant_id,
                    item.app_id,
                    item.lease_epoch,
                    owner,
                    None,
                )
        return None

    def heartbeat(
        self,
        tenant_id: UUID,
        app_id: str,
        dispatch_id: UUID,
        owner: str,
        epoch: int,
        lease_seconds: int,
    ) -> bool:
        self.calls.append(("heartbeat", (dispatch_id, owner, epoch, lease_seconds)))
        return self.beat_ok

    def release(
        self, tenant_id: UUID, app_id: str, dispatch_id: UUID, owner: str, epoch: int
    ) -> bool:
        if self.release_error:
            raise RuntimeError("db down")
        self.calls.append(("release", (dispatch_id, owner, epoch)))
        return True

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


class FakeStore:
    def __init__(self, intent: str = "none") -> None:
        self.task = TaskRow(uuid4(), "t1", "running", "cloud_repo_read", "1")
        self.intent = intent

    def load_tasks(self, mission_id: UUID) -> list[TaskRow]:
        return [self.task]

    def intent_state(self, task_id: UUID) -> str:
        return self.intent

    def load_mission(self, mission_id: UUID) -> MissionView:
        return MissionView(
            mission_id,
            TENANT,
            APP,
            "t",
            "o",
            MissionState.RUNNING,
            1,
            datetime(2030, 1, 1, tzinfo=UTC),
            "corr-1",
        )


class FakeRunner:
    """Stands in for ``WorkerRunner``: runs ``tasks`` tasks, checking stop between them."""

    def __init__(
        self,
        should_stop: Callable[[], bool],
        tasks: int = 1,
        outcome: str = "terminal",
        on_task: Callable[[int], None] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.should_stop = should_stop
        self.tasks = tasks
        self.outcome = outcome
        self.on_task = on_task
        self.error = error
        self.done = 0
        self.claims: list[WorkerClaim] = []

    async def run(self, claim: WorkerClaim) -> RunResult:
        self.claims.append(claim)
        if self.error is not None:
            raise self.error
        for index in range(self.tasks):
            if self.should_stop():
                return RunResult("stopped", MissionState.RUNNING, "stop_requested")
            self.done += 1
            if self.on_task:
                self.on_task(index)
        return RunResult(self.outcome, MissionState.RUNNING)  # type: ignore[arg-type]


@dataclass
class FakeAssembler:
    intent: str = "none"
    tasks: int = 1
    outcome: str = "terminal"
    error: Exception | None = None
    on_task: Callable[[int], None] | None = None
    built: list[ClaimRunner] = field(default_factory=list)
    housekeeping_calls: list[tuple[UUID, str]] = field(default_factory=list)

    def for_claim(self, claim: DispatchClaim, should_stop: Callable[[], bool]) -> ClaimRunner:
        fenced = DispatchFencedTxProvider(object(), UUID(claim.tenant_id), claim.app_id, claim)  # type: ignore[arg-type]
        runner = FakeRunner(should_stop, self.tasks, self.outcome, self.on_task, self.error)
        wiring = ClaimRunner(
            runner=runner,  # type: ignore[arg-type]
            store=FakeStore(self.intent),  # type: ignore[arg-type]
            fenced=fenced,
            broker_deps=ToolBrokerDeps(registry=object(), fenced=fenced),
        )
        self.built.append(wiring)
        return wiring

    def housekeep(self, tenant_id: UUID, app_id: str) -> int:
        self.housekeeping_calls.append((tenant_id, app_id))
        return 2


def _poller(
    gateway: FakeGateway,
    assembler: FakeAssembler,
    shutdown: ShutdownFlag | None = None,
    lease: int = 30,
    poll: int = 5,
) -> Poller:
    return Poller(
        app_ids=[APP],
        gateway=gateway,
        assembler=assembler,
        owner="w1",
        poll_interval_seconds=poll,
        lease_seconds=lease,
        shutdown=shutdown,
        heartbeat_factory=lambda c: Heartbeat(
            gateway, c, lease, heartbeat_interval_seconds(lease), wait=lambda s: True
        ),
    )


# ------------------------------------------------------------------ settings guard


@pytest.mark.parametrize(("poll", "lease"), [(5, 10), (30, 60), (10, 15)])
def test_lease_not_greater_than_twice_poll_is_rejected(poll: int, lease: int) -> None:
    with pytest.raises(ValueError, match="ZOGO_WORKER_LEASE_SECONDS"):
        validate_lease(poll, lease)
    with pytest.raises(ValueError):
        _poller(FakeGateway(), FakeAssembler(), lease=lease, poll=poll)


def test_lease_above_twice_poll_is_accepted() -> None:
    validate_lease(5, 11)


@pytest.mark.parametrize(("lease", "expected"), [(10, 3), (30, 10), (60, 20), (31, 10), (900, 300)])
def test_heartbeat_interval_is_one_third_of_the_lease_rounded_down(
    lease: int, expected: int
) -> None:
    assert heartbeat_interval_seconds(lease) == expected


def test_build_poller_exits_non_zero_on_bad_timing(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = build_runtime(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_DATABASE_URL": "postgresql://zogo_platform:pw@localhost:5432/zogo",
        },
        discover=lambda group: [],
        check_roles=lambda engines: None,
    )
    try:
        # Settings already reject this, so force the poller-level guard with a patched value.
        object.__setattr__(runtime.settings, "worker_lease_seconds", 10)
        object.__setattr__(runtime.settings, "worker_poll_interval_seconds", 5)
        with pytest.raises(SystemExit) as info:
            build_poller(runtime, FakeAssembler(), gateway=FakeGateway())
        assert info.value.code == 1
    finally:
        runtime.engines.dispose()


def test_tenants_come_from_the_database_and_each_claim_is_scoped_to_its_tenant() -> None:
    other = uuid4()
    first = _claim()
    second = DispatchClaim(str(uuid4()), str(uuid4()), str(other), APP, 1, "", None)
    gateway = FakeGateway([first, second])
    assembler = FakeAssembler()
    stats = _poller(gateway, assembler).poll_once()
    assert stats == 2
    assert gateway.names().count("due") == 1  # one discovery per app, no tenant argument
    assert gateway.claim_tenants == [TENANT, other]


def test_no_worker_tenant_configuration_remains() -> None:
    import zogo_worker.dispatch_gateway as gateway_module
    import zogo_worker.main as main_module

    assert not hasattr(main_module, "tenants_from_environment")
    assert not hasattr(gateway_module, "TenantDirectory")
    assert not hasattr(main_module, "TENANT_IDS_VARIABLE")


def test_main_without_assembler_only_reports_readiness(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = {
        "ZOGO_ENV": "test",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": "postgresql://zogo_platform:pw@localhost:5432/zogo",
    }
    with caplog.at_level(logging.INFO, logger="zogo_worker.main"):
        code = main(env, discover=lambda g: [], check_roles=lambda e: None, once=True)
    assert code == 0
    assert "worker ready" in caplog.text


# ------------------------------------------------------------------ heartbeat


def test_heartbeat_carries_epoch_owner_and_lease_and_stops_when_told() -> None:
    claim = _claim(epoch=7, owner="w9")
    gateway = FakeGateway()
    waits: list[float] = []

    def wait(seconds: float) -> bool:
        waits.append(seconds)
        return len(waits) > 3  # three beats, then stop

    Heartbeat(gateway, claim, 30, 10, wait=wait).run()
    beats = [args for name, args in gateway.calls if name == "heartbeat"]
    assert len(beats) == 3
    assert all(b == (UUID(claim.dispatch_id), "w9", 7, 30) for b in beats)
    assert waits == [10, 10, 10, 10]


def test_heartbeat_marks_the_lease_lost_and_exits() -> None:
    heartbeat = Heartbeat(FakeGateway(beat_ok=False), _claim(), 30, 10, wait=lambda s: False)
    heartbeat.run()
    assert heartbeat.lost.is_set()


def test_heartbeat_database_error_is_not_a_lost_lease() -> None:
    class Broken(FakeGateway):
        def heartbeat(self, *args: Any) -> bool:
            raise RuntimeError("down")

    heartbeat = Heartbeat(Broken(), _claim(), 30, 10, wait=lambda s: True)
    assert heartbeat.beat() is True
    assert not heartbeat.lost.is_set()


# ------------------------------------------------------------------ poll loop and release


def test_claim_runs_the_mission_then_releases_the_lease() -> None:
    claim = _claim()
    gateway = FakeGateway([claim])
    assembler = FakeAssembler(tasks=2)
    stats = _poller(gateway, assembler).poll_once()
    assert stats == 1
    assert gateway.names() == ["due", "claim", "release"]
    runner = assembler.built[0].runner
    assert isinstance(runner, FakeRunner) and runner.done == 2
    assert runner.claims[0].correlation_id == "corr-1"
    release = gateway.calls[-1][1]
    assert release == (UUID(claim.dispatch_id), "w1", claim.lease_epoch)


def test_lease_is_not_released_while_an_intent_is_intended() -> None:
    gateway = FakeGateway([_claim()])
    poller = _poller(gateway, FakeAssembler(intent="intended"))
    poller.poll_once()
    assert "release" not in gateway.names()
    assert poller.stats.kept_lease == 1


@pytest.mark.parametrize("intent", ["none", "receipted", "unresolved"])
def test_lease_is_released_for_every_other_intent_state(intent: str) -> None:
    gateway = FakeGateway([_claim()])
    _poller(gateway, FakeAssembler(intent=intent)).poll_once()
    assert "release" in gateway.names()


def test_sigterm_stops_between_tasks_and_still_releases() -> None:
    shutdown = ShutdownFlag()
    gateway = FakeGateway([_claim()])
    assembler = FakeAssembler(tasks=3, on_task=lambda i: shutdown.request() if i == 0 else None)
    poller = _poller(gateway, assembler, shutdown)
    poller.poll_once()
    runner = assembler.built[0].runner
    assert isinstance(runner, FakeRunner)
    assert runner.done == 1  # the task in flight finished, the next one never started
    assert poller.stats.results[0].outcome == "stopped"
    assert "release" in gateway.names()


def test_sigterm_with_an_intended_intent_keeps_the_lease() -> None:
    shutdown = ShutdownFlag()
    gateway = FakeGateway([_claim()])
    assembler = FakeAssembler(tasks=3, intent="intended", on_task=lambda i: shutdown.request())
    _poller(gateway, assembler, shutdown).poll_once()
    assert "release" not in gateway.names()


def test_signal_handler_sets_the_flag_and_restores_previous_handlers() -> None:
    flag = ShutdownFlag()
    before = signal.getsignal(signal.SIGTERM)
    restore = install_signal_handlers(flag)
    try:
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler) and handler is not before
        assert not flag.is_set()
        handler(signal.SIGTERM, None)
        assert flag.is_set()
    finally:
        restore()
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_lost_lease_stops_the_runner_and_skips_release() -> None:
    gateway = FakeGateway([_claim()], beat_ok=False)

    def heartbeat_factory(c: DispatchClaim) -> Heartbeat:
        hb = Heartbeat(gateway, c, 30, 10, wait=lambda s: False)
        hb.beat()  # lease lost before the first task
        return hb

    poller = Poller(
        app_ids=[APP],
        gateway=gateway,
        assembler=(assembler := FakeAssembler(tasks=2)),
        owner="w1",
        poll_interval_seconds=5,
        lease_seconds=30,
        heartbeat_factory=heartbeat_factory,
    )
    poller.poll_once()
    runner = assembler.built[0].runner
    assert isinstance(runner, FakeRunner) and runner.done == 0
    assert "release" not in gateway.names()


def test_stale_lease_result_is_not_released() -> None:
    gateway = FakeGateway([_claim()])
    _poller(gateway, FakeAssembler(outcome="stale_lease")).poll_once()
    assert "release" not in gateway.names()


def test_runner_crash_keeps_the_lease_and_the_loop_alive() -> None:
    gateway = FakeGateway([_claim()])
    poller = _poller(gateway, FakeAssembler(error=RuntimeError("boom")))
    assert poller.poll_once() == 0 or poller.stats.failed == 1
    assert "release" not in gateway.names()
    assert poller.stats.failed == 1


def test_no_due_dispatch_means_no_tenant_and_no_housekeeping() -> None:
    gateway = FakeGateway([])
    assembler = FakeAssembler()
    poller = _poller(gateway, assembler)
    assert poller.poll_once() == 0
    assert assembler.housekeeping_calls == []
    assert assembler.built == []


def test_discovery_failure_is_counted_and_the_loop_survives() -> None:
    class Down(FakeGateway):
        def due(self, app_id: str, limit: int) -> list[DueDispatch]:
            raise RuntimeError("db down")

    poller = _poller(Down(), FakeAssembler())
    assert poller.poll_once() == 0
    assert poller.stats.failed == 1


def test_a_dispatch_claimed_by_someone_else_is_skipped() -> None:
    class Lost(FakeGateway):
        def claim(self, *args: Any) -> DispatchClaim | None:
            return None

    gateway = Lost([_claim()])
    assembler = FakeAssembler()
    _poller(gateway, assembler).poll_once()
    assert assembler.built == []
    assert assembler.housekeeping_calls == [(TENANT, APP)]


def test_once_runs_a_single_bounded_cycle() -> None:
    gateway = FakeGateway([_claim(), _claim()])
    poller = _poller(gateway, FakeAssembler())
    stats = poller.run(once=True)
    assert stats.claimed == 1  # one claim per tenant and app per cycle
    assert gateway.names().count("due") == 1


def test_run_stops_when_shutdown_is_requested_during_the_wait() -> None:
    shutdown = ShutdownFlag()
    cycles = 0

    class Counting(FakeGateway):
        def due(self, app_id: str, limit: int) -> list[DueDispatch]:
            nonlocal cycles
            cycles += 1
            if cycles == 2:
                shutdown.request()
            return []

    poller = _poller(Counting(), FakeAssembler(), shutdown)
    poller.shutdown.wait = lambda timeout: poller.shutdown.is_set()  # type: ignore[method-assign]
    poller.run()
    assert cycles == 2


# ------------------------------------------------------------------ one provider per claim


class _Engines:
    def for_app(self, app_id: str) -> object:
        return object()


def _services() -> SharedServices:
    class Sink:
        def insert(self, *args: Any) -> None: ...
        def append(self, *args: Any) -> None: ...
        def decide(self, *args: Any) -> Any: ...

    return SharedServices(
        registry=ToolRegistry(),
        mission_types={},
        runner_settings=RunnerSettings(),
        housekeeping_runtime=FakeRuntime(),
        runtime_for=lambda deps: FakeRuntime(),
        invocations_for=lambda engine, claim: Sink(),
        events_for=lambda engine, claim: Sink(),
        policy_for=lambda engine, claim: Sink(),
    )


def test_toolinvoker_and_toolbroker_bundle_hold_the_same_fenced_provider() -> None:
    assembler = SqlRunnerAssembler(_Engines(), _services(), "w1")  # type: ignore[arg-type]
    wiring = assembler.for_claim(_claim(), lambda: False)
    provider = wiring.fenced
    assert isinstance(provider, DispatchFencedTxProvider)
    assert wiring.runner.invoker is not None
    assert wiring.runner.invoker.fenced is provider  # type: ignore[attr-defined]
    assert wiring.broker_deps.fenced is provider
    assert wiring.runner.fenced is provider
    assert wiring.runner.tools is wiring.broker_deps


def test_each_claim_gets_its_own_provider() -> None:
    assembler = SqlRunnerAssembler(_Engines(), _services(), "w1")  # type: ignore[arg-type]
    first = assembler.for_claim(_claim(), lambda: False)
    second = assembler.for_claim(_claim(), lambda: False)
    assert first.fenced is not second.fenced


def test_broker_deps_build_a_toolbroker_holding_the_same_provider() -> None:
    from agent_runtime.schemas.request_result import RuntimeContext

    assembler = SqlRunnerAssembler(_Engines(), _services(), "w1")  # type: ignore[arg-type]
    wiring = assembler.for_claim(_claim(), lambda: False)
    ctx = RuntimeContext(
        tenant_id=TENANT,
        app_id=APP,
        mission_id=uuid4(),
        task_id=uuid4(),
        actor_issuer="zogo-system",
        actor_subject="w1",
        actor_role="system",
        correlation_id="c",
    )
    broker = wiring.broker_deps.build_broker(cfg=object(), ctx=ctx)
    assert broker.fenced is wiring.runner.invoker.fenced  # type: ignore[union-attr]


# ------------------------------------------------------------------ SqlDispatchGateway


def test_sql_gateway_discovers_with_an_app_only_scope_and_claims_with_the_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    import zogo_worker.dispatch_gateway as gateway_module

    opened: list[tuple[str, tuple[Any, ...]]] = []

    @contextmanager
    def app_tx(engine: object, app_id: str) -> Any:
        opened.append(("app", (app_id,)))
        yield "session"

    @contextmanager
    def scoped_tx(engine: object, tenant_id: UUID, app_id: str) -> Any:
        opened.append(("scoped", (tenant_id, app_id)))
        yield "session"

    class Repo:
        def __init__(self, session: object) -> None: ...

        def discover_due(self, limit: int) -> list[DueDispatch]:
            return [DueDispatch("d", "m", str(TENANT))]

        def claim(self, dispatch_id: UUID, owner: str, lease: int) -> None:
            return None

    monkeypatch.setattr(gateway_module, "app_transaction", app_tx)
    monkeypatch.setattr(gateway_module, "scoped_transaction", scoped_tx)
    monkeypatch.setattr(gateway_module, "DispatchRepository", Repo)
    gateway = gateway_module.SqlDispatchGateway(_Engines())  # type: ignore[arg-type]
    assert gateway.due(APP, 10) == [DueDispatch("d", "m", str(TENANT))]
    assert gateway.claim(TENANT, APP, uuid4(), "w1", 30) is None
    assert opened == [("app", (APP,)), ("scoped", (TENANT, APP))]
