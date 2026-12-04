"""Deterministic Home simulation lifecycle helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .clock import Clock, SystemClock, VirtualClock
from .models import FailureMode


class ScenarioUnknownError(ValueError):
    pass


class FailureModeUnknownError(ValueError):
    pass


@dataclass(frozen=True)
class Simulation:
    simulation_id: UUID
    household_id: UUID
    scenario_id: str
    seed: int
    failure_mode: FailureMode
    status: str = "running"
    simulated: bool = True


class ClockResolver:
    @staticmethod
    def for_household(
        simulation: Simulation | None = None,
        *,
        virtual_clock: VirtualClock | None = None,
    ) -> Clock:
        if virtual_clock is not None:
            return virtual_clock
        if simulation is None:
            return SystemClock()
        return SystemClock()


class SimulationService:
    def __init__(self, max_advance_seconds: int = 3600) -> None:
        self._max_advance_seconds = max_advance_seconds
        self._running: dict[UUID, tuple[Simulation, VirtualClock]] = {}

    def create(
        self,
        simulation_id: UUID,
        household_id: UUID,
        scenario_id: str,
        seed: int,
        failure_mode: FailureMode,
        start: datetime,
    ) -> tuple[Simulation, VirtualClock]:
        if household_id in self._running:
            raise ValueError("simulation_already_running")
        if scenario_id not in {
            "water_leak_basement_v1",
            "water_leak_ambiguous_v1",
            "gas_leak_kitchen_v1",
            "fire_suspected_v1",
            "smoke_cooking_v1",
            "stale_sensor_v1",
            "duplicates_out_of_order_v1",
            "injection_labels_v1",
        }:
            raise ScenarioUnknownError("scenario_unknown")
        try:
            FailureMode(failure_mode)
        except ValueError as error:
            raise FailureModeUnknownError("failure_mode_unknown") from error
        clock = VirtualClock(start)
        simulation = Simulation(
            simulation_id=simulation_id,
            household_id=household_id,
            scenario_id=scenario_id,
            seed=seed,
            failure_mode=FailureMode(failure_mode),
        )
        self._running[household_id] = (simulation, clock)
        return simulation, clock

    def advance(self, household_id: UUID, seconds: int) -> datetime:
        if household_id not in self._running:
            raise ValueError("simulation_not_running")
        if seconds < 1 or seconds > self._max_advance_seconds:
            raise ValueError("advance_too_large")
        _, clock = self._running[household_id]
        return clock.advance(seconds)

    def stop(self, household_id: UUID) -> Simulation:
        if household_id not in self._running:
            raise ValueError("simulation_not_running")
        simulation, _ = self._running.pop(household_id)
        return Simulation(
            simulation_id=simulation.simulation_id,
            household_id=simulation.household_id,
            scenario_id=simulation.scenario_id,
            seed=simulation.seed,
            failure_mode=simulation.failure_mode,
            status="stopped",
            simulated=True,
        )
