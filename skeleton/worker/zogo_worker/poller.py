"""Poll loop, heartbeat and per-claim wiring of the mission worker (R7, R8.1, R27.9).

One claimed Dispatch_Record gets exactly one ``DispatchFencedTxProvider``. The same object goes to
the mission-engine ``ToolInvoker`` and to the agent-runtime ``ToolBroker`` dependency bundle, so a
``db_writing`` tool is lease-fenced whichever path calls it.

SIGTERM sets a flag. The runner checks it between tasks, never inside one. After the run the lease
is released unless an action intent is still ``intended``: then the outcome of a provider call is
unknown and the lease is left to expire, so a reclaim goes through the resume rules (R8.3).
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from types import FrameType
from typing import Any, Protocol
from uuid import UUID

from agent_runtime.tools.broker import ToolBroker
from mission_core.repositories.dispatch import DispatchClaim, DueDispatch
from mission_core.services.fenced_tx import DispatchFencedTxProvider
from mission_core.services.runner_ports import RunnerStore, RunResult
from mission_core.services.worker_runner import WorkerClaim, WorkerRunner

from zogo_worker.dispatch_gateway import DispatchGateway

_logger = logging.getLogger("zogo_worker.poller")

_DISCOVERY_LIMIT = 50


def heartbeat_interval_seconds(lease_seconds: int) -> int:
    """One third of the lease, rounded down, at least one second."""

    return max(1, lease_seconds // 3)


def validate_lease(poll_interval_seconds: int, lease_seconds: int) -> None:
    """R7.11: the lease must be longer than twice the poll interval."""

    if lease_seconds <= 2 * poll_interval_seconds:
        raise ValueError(
            "ZOGO_WORKER_LEASE_SECONDS must be greater than 2 * ZOGO_WORKER_POLL_INTERVAL_SECONDS"
        )


# ---------------------------------------------------------------------------- shutdown


class ShutdownFlag:
    """Set by the SIGTERM handler, read between tasks and between poll cycles."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def request(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float) -> bool:
        """Sleep up to ``timeout`` seconds; return True as soon as shutdown is requested."""

        return self._event.wait(timeout)


def install_signal_handlers(flag: ShutdownFlag) -> Callable[[], None]:
    """Route SIGTERM and SIGINT to ``flag``. Returns a function that restores the old handlers."""

    def handler(signum: int, frame: FrameType | None) -> None:
        _logger.info("shutdown requested: signal=%d", signum)
        flag.request()

    previous = {sig: signal.signal(sig, handler) for sig in (signal.SIGTERM, signal.SIGINT)}

    def restore() -> None:
        for sig, old in previous.items():
            signal.signal(sig, old)

    return restore


# ---------------------------------------------------------------------------- heartbeat


class Heartbeat:
    """Extends the lease every ``interval_seconds`` with the claimed epoch (R7.4).

    ``beat`` returns False when the lease is no longer ours; ``lost`` is then set and the runner
    stops at the next task boundary. A database error is logged and retried on the next beat.
    """

    def __init__(
        self,
        gateway: DispatchGateway,
        claim: DispatchClaim,
        lease_seconds: int,
        interval_seconds: int,
        *,
        wait: Callable[[float], bool] | None = None,
    ) -> None:
        self._gateway = gateway
        self._claim = claim
        self._lease_seconds = lease_seconds
        self.interval_seconds = interval_seconds
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._wait = wait or self._stop.wait
        self._thread: threading.Thread | None = None

    def beat(self) -> bool:
        c = self._claim
        try:
            ok = self._gateway.heartbeat(
                UUID(c.tenant_id),
                c.app_id,
                UUID(c.dispatch_id),
                c.lease_owner,
                c.lease_epoch,
                self._lease_seconds,
            )
        except Exception:
            _logger.exception("heartbeat failed: dispatch_id=%s", c.dispatch_id)
            return True  # unknown, not lost: the next beat decides
        if not ok:
            self.lost.set()
        return ok

    def run(self) -> None:
        while not self._wait(self.interval_seconds):
            if not self.beat():
                return

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="mission-heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


# ---------------------------------------------------------------------------- wiring


@dataclass(frozen=True)
class ToolBrokerDeps:
    """Dependency bundle for the agent-runtime ``ToolBroker`` of one claimed dispatch."""

    registry: object
    fenced: DispatchFencedTxProvider
    policy: object = None
    invocations: object = None
    events: object = None
    redactor: object = None
    meter: object = None
    settings: object = None

    def build_broker(self, cfg: object, ctx: Any) -> ToolBroker:
        events = self.events
        bind = getattr(events, "for_runtime", None)
        if callable(bind):  # worker sink: bind the agent-runtime EventSink to this mission
            events = bind(ctx.mission_id, ctx.correlation_id)
        return ToolBroker(
            cfg=cfg,
            ctx=ctx,
            registry=self.registry,
            policy=self.policy,
            fenced=self.fenced,
            invocations=self.invocations,
            events=events,
            redactor=self.redactor,
            meter=self.meter,
            settings=self.settings,
        )


@dataclass(frozen=True)
class ClaimRunner:
    """Everything built for one claim. ``fenced`` is the single provider of that claim."""

    runner: WorkerRunner
    store: RunnerStore
    fenced: DispatchFencedTxProvider
    broker_deps: ToolBrokerDeps
    extras: dict[str, object] = field(default_factory=dict)

    def has_intended_intent(self, mission_id: UUID) -> bool:
        """True while a running task has an action intent that is still ``intended``."""

        for task in self.store.load_tasks(mission_id):
            if task.status == "running" and self.store.intent_state(task.task_id) == "intended":
                return True
        return False

    def correlation_id(self, mission_id: UUID) -> str:
        return self.store.load_mission(mission_id).correlation_id


class RunnerAssembler(Protocol):
    """Builds the runner of one claim and the housekeeping pass of one tenant and app."""

    def for_claim(self, claim: DispatchClaim, should_stop: Callable[[], bool]) -> ClaimRunner: ...

    def housekeep(self, tenant_id: UUID, app_id: str) -> int: ...


# ---------------------------------------------------------------------------- poller


@dataclass
class PollStats:
    claimed: int = 0
    released: int = 0
    kept_lease: int = 0
    failed: int = 0
    housekept: int = 0
    results: list[RunResult] = field(default_factory=list)


class Poller:
    def __init__(
        self,
        *,
        app_ids: Sequence[str],
        gateway: DispatchGateway,
        assembler: RunnerAssembler,
        owner: str,
        poll_interval_seconds: int,
        lease_seconds: int,
        shutdown: ShutdownFlag | None = None,
        heartbeat_factory: Callable[[DispatchClaim], Heartbeat] | None = None,
    ) -> None:
        validate_lease(poll_interval_seconds, lease_seconds)
        self._apps = tuple(app_ids)
        self._gateway = gateway
        self._assembler = assembler
        self._owner = owner
        self._poll = poll_interval_seconds
        self._lease = lease_seconds
        self.shutdown = shutdown or ShutdownFlag()
        self._heartbeat_factory = heartbeat_factory or self._default_heartbeat
        self.stats = PollStats()

    def _default_heartbeat(self, claim: DispatchClaim) -> Heartbeat:
        return Heartbeat(self._gateway, claim, self._lease, heartbeat_interval_seconds(self._lease))

    # -- one cycle

    def poll_once(self) -> int:
        """One pass over every app and tenant. Returns the number of claims processed."""

        processed = 0
        for app_id in self._apps:
            if self.shutdown.is_set():
                return processed
            try:
                by_tenant = self._discover(app_id)
            except Exception:
                self.stats.failed += 1
                _logger.exception("dispatch discovery failed: app_id=%s", app_id)
                continue
            for tenant_id, dues in by_tenant.items():
                if self.shutdown.is_set():
                    return processed
                try:
                    claim = self._claim_one(tenant_id, app_id, dues)
                    if claim is None:
                        self.stats.housekept += self._assembler.housekeep(tenant_id, app_id)
                        continue
                    self._process(claim)
                    processed += 1
                except Exception:
                    self.stats.failed += 1
                    _logger.exception("poll failed: app_id=%s", app_id)
        return processed

    def _discover(self, app_id: str) -> dict[UUID, list[DueDispatch]]:
        """Due dispatches of the app grouped by the tenant the database returned, oldest first."""

        grouped: dict[UUID, list[DueDispatch]] = {}
        for due in self._gateway.due(app_id, _DISCOVERY_LIMIT):
            grouped.setdefault(UUID(due.tenant_id), []).append(due)
        return grouped

    def _claim_one(
        self, tenant_id: UUID, app_id: str, dues: Sequence[DueDispatch]
    ) -> DispatchClaim | None:
        for due in dues:
            claim = self._gateway.claim(
                tenant_id, app_id, UUID(due.dispatch_id), self._owner, self._lease
            )
            if claim is not None:
                return claim
        return None

    # -- one claim

    def _process(self, claim: DispatchClaim) -> None:
        self.stats.claimed += 1
        heartbeat = self._heartbeat_factory(claim)
        heartbeat.start()
        try:
            wiring, result = self._run_claim(claim, heartbeat)
        except Exception:
            # Keep the lease: expiry hands the mission to a reclaim with the resume rules.
            self.stats.failed += 1
            _logger.exception("claim failed: dispatch_id=%s", claim.dispatch_id)
            return
        finally:
            heartbeat.stop()
        self.stats.results.append(result)
        self._release_unless_intended(claim, wiring, result, heartbeat)

    def _run_claim(
        self, claim: DispatchClaim, heartbeat: Heartbeat
    ) -> tuple[ClaimRunner, RunResult]:
        def should_stop() -> bool:
            return self.shutdown.is_set() or heartbeat.lost.is_set()

        wiring = self._assembler.for_claim(claim, should_stop)
        mission_id = UUID(claim.mission_id)
        try:
            correlation_id = wiring.correlation_id(mission_id)
        except Exception:
            correlation_id = "-"
        worker_claim = WorkerClaim(
            tenant_id=claim.tenant_id,
            app_id=claim.app_id,
            mission_id=claim.mission_id,
            dispatch_id=claim.dispatch_id,
            correlation_id=correlation_id,
            worker_id=self._owner,
        )
        return wiring, asyncio.run(wiring.runner.run(worker_claim))

    def _release_unless_intended(
        self, claim: DispatchClaim, wiring: ClaimRunner, result: RunResult, heartbeat: Heartbeat
    ) -> None:
        if result.outcome == "stale_lease" or heartbeat.lost.is_set():
            return
        try:
            if wiring.has_intended_intent(UUID(claim.mission_id)):
                self.stats.kept_lease += 1
                _logger.warning("lease kept, intent is intended: dispatch_id=%s", claim.dispatch_id)
                return
        except Exception:
            self.stats.kept_lease += 1
            _logger.exception("intent check failed, lease kept: dispatch_id=%s", claim.dispatch_id)
            return
        try:
            self._gateway.release(
                UUID(claim.tenant_id),
                claim.app_id,
                UUID(claim.dispatch_id),
                claim.lease_owner,
                claim.lease_epoch,
            )
            self.stats.released += 1
        except Exception:
            self.stats.failed += 1
            _logger.exception("release failed: dispatch_id=%s", claim.dispatch_id)

    # -- loop

    def run(self, *, once: bool = False) -> PollStats:
        """Poll until SIGTERM. ``once`` runs exactly one cycle (bounded mode for tests)."""

        while not self.shutdown.is_set():
            self.poll_once()
            if once:
                break
            if self.shutdown.wait(self._poll):
                break
        return self.stats
