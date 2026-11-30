"""Mission repository and fenced transaction unit tests."""

from __future__ import annotations

from uuid import uuid4

from mission_core.repositories.base import MissionRepository
from mission_core.services.fenced_tx import FencedTx


def test_mission_repository_carries_tenant_and_app_scope() -> None:
    tenant_id = uuid4()
    repository = MissionRepository(object(), tenant_id, "cloud")  # type: ignore[arg-type]
    assert repository.tenant_id == tenant_id
    assert repository.app_id == "cloud"


def test_fenced_tx_carries_dispatch_identity() -> None:
    class Dispatch:
        dispatch_id = "d-1"
        lease_epoch = 7
        lease_owner = "worker-1"

    fenced = FencedTx(object(), uuid4(), "cloud", Dispatch())  # type: ignore[arg-type]
    assert fenced.dispatch.lease_epoch == 7
    assert fenced.dispatch.lease_owner == "worker-1"
