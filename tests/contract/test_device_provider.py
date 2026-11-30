from __future__ import annotations

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime
from uuid import UUID, uuid5

import pytest
from agent_runtime.tools.invoker_ports import DefinitiveAdapterError
from pydantic import ValidationError
from zogo_home.clock import VirtualClock
from zogo_home.containment import (
    CloseValveAction,
    CloseValveParameters,
    DeviceSnapshot,
    ProviderError,
    SimulatedReceipt,
    SimulatorActionProvider,
)
from zogo_home.devices import DeviceCapabilityRegistry
from zogo_home.models import DeviceCreate, DeviceType, FailureMode
from zogo_home.namespace import ZOGO_HOME_NAMESPACE

NOW = datetime(2025, 1, 1, tzinfo=UTC)
FENCED_TX = nullcontext


def _device(
    device_id: UUID | None = None,
    *,
    device_type: DeviceType = DeviceType.WATER_SHUTOFF_VALVE,
    status: str = "active",
    capabilities: frozenset[str] = frozenset({"close_valve"}),
) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id=device_id or UUID(int=1),
        device_type=device_type,
        status=status,  # type: ignore[arg-type]
        zone_ids=frozenset({"zone-1"}),
        capabilities=capabilities,
        online=True,
    )


def test_provider_discovers_only_supported_simulated_capabilities() -> None:
    provider = SimulatorActionProvider(clock=VirtualClock(NOW))
    registry = DeviceCapabilityRegistry()
    valve = _device()
    hub = _device(UUID(int=2), device_type=DeviceType.SENSOR_HUB, capabilities=frozenset())

    assert provider.discover_capabilities(valve) == ("close_valve",)
    assert provider.discover_capabilities(hub) == ()
    assert registry.discover(tenant_id="tenant-a", device=valve, discovered_at=NOW) == (
        "close_valve",
    )
    records = registry.get("tenant-a", valve.device_id)
    assert len(records) == 1
    assert records[0].capability == "close_valve"
    assert records[0].tenant_id == "tenant-a" and records[0].app_id == "home"
    assert records[0].simulated is True
    assert registry.discover(tenant_id="tenant-a", device=hub, discovered_at=NOW) == ()
    assert registry.get("tenant-a", hub.device_id) == ()
    assert registry.get("tenant-b", valve.device_id) == ()
    with pytest.raises(ValueError, match="home_app_scope_required"):
        registry.get("tenant-a", valve.device_id, app_id="cloud")


def test_capability_is_not_accepted_from_device_create_payload() -> None:
    with pytest.raises(ValidationError):
        DeviceCreate.model_validate(
            {
                "device_type": "water_shutoff_valve",
                "label": "Simulated valve",
                "serves_zone_ids": [str(UUID(int=3))],
                "capability": "close_valve",
            }
        )
    with pytest.raises(ValidationError):
        CloseValveParameters.model_validate(
            {
                "device_id": str(UUID(int=1)),
                "incident_id": str(UUID(int=2)),
                "simulated": True,
                "client_declared_capability": "close_valve",
            }
        )


def test_provider_refuses_unknown_capability_and_disabled_device() -> None:
    provider = SimulatorActionProvider(clock=VirtualClock(NOW))
    device = _device()
    provider.register_device(device)
    with pytest.raises(DefinitiveAdapterError, match="capability_not_supported"):
        asyncio.run(
            provider.execute(
                CloseValveAction(device.device_id, UUID(int=3), capability="unknown"),  # type: ignore[arg-type]
                "unknown-capability",
                fenced_tx_factory=FENCED_TX,
            )
        )

    disabled = _device(UUID(int=4), status="disabled")
    provider.register_device(disabled)
    with pytest.raises(DefinitiveAdapterError, match="device_disabled"):
        asyncio.run(
            provider.execute(
                CloseValveAction(disabled.device_id, UUID(int=5)),
                "disabled-device",
                fenced_tx_factory=FENCED_TX,
            )
        )
    assert provider.call_count == 0


def test_provider_duplicate_calls_are_concurrency_safe_and_receipt_is_stable() -> None:
    provider = SimulatorActionProvider(clock=VirtualClock(NOW))
    device = _device()
    provider.register_device(device)
    action = CloseValveAction(device.device_id, UUID(int=6))

    async def execute_many() -> list[SimulatedReceipt]:
        return await asyncio.gather(
            *(
                provider.execute(
                    action,
                    "mission:task:0",
                    fenced_tx_factory=FENCED_TX,
                )
                for _ in range(5)
            )
        )

    receipts = asyncio.run(execute_many())
    assert len(set(receipts)) == 1
    assert receipts[0].receipt_id.version == 5
    assert receipts[0].receipt_id == uuid5(ZOGO_HOME_NAMESPACE, "mission:task:0")
    assert receipts[0].simulated is True
    assert provider.call_count == 1
    assert provider.read_state(device.device_id) == "closed"


def test_stuck_valve_does_not_change_state_but_returns_simulated_receipt() -> None:
    provider = SimulatorActionProvider(
        clock=VirtualClock(NOW),
        failure_mode=FailureMode.VALVE_STUCK_OPEN,
    )
    device = _device()
    provider.register_device(device)

    receipt = asyncio.run(
        provider.execute(
            CloseValveAction(device.device_id, UUID(int=7)),
            "mission:task:stuck",
            fenced_tx_factory=FENCED_TX,
        )
    )
    assert receipt.status == "accepted"
    assert receipt.simulated is True
    assert provider.read_state(device.device_id) == "open"


@pytest.mark.parametrize(
    ("failure_mode", "exception_type"),
    [
        (FailureMode.DEVICE_TIMEOUT, TimeoutError),
        (FailureMode.PROVIDER_ERROR, ProviderError),
    ],
)
def test_provider_failures_never_claim_application_or_retry(
    failure_mode: FailureMode,
    exception_type: type[Exception],
) -> None:
    provider = SimulatorActionProvider(clock=VirtualClock(NOW), failure_mode=failure_mode)
    device = _device()
    provider.register_device(device)
    action = CloseValveAction(device.device_id, UUID(int=8))

    with pytest.raises(exception_type):
        asyncio.run(
            provider.execute(
                action,
                f"mission:task:{failure_mode.value}",
                fenced_tx_factory=FENCED_TX,
            )
        )

    assert provider.call_count == 1
    assert provider.read_state(device.device_id) == "open"
