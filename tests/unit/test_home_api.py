from __future__ import annotations

from collections.abc import Sequence
from typing import cast
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppRegistry
from platform_core.registry.loader import AppLoadResult
from platform_core.tenant_resolution import Membership
from zogo_api.main import API_PREFIX, create_app
from zogo_api.settings import load_settings
from zogo_home.manifest import get_app_definition

TENANT_A, TENANT_B = uuid4(), uuid4()


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        tenant_id = TENANT_B if subject == "tenant-b" else TENANT_A
        return [Membership(tenant_id, str(tenant_id), Role.OWNER)]

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return ["home"]


def _client() -> TestClient:
    registry = AppRegistry()
    registry.register_definition(get_app_definition())
    result = AppLoadResult(("home",), ())
    settings = load_settings(
        {
            "ZOGO_ENV": "test",
            "ZOGO_AUTH_MODE": "local_test",
            "ZOGO_DATABASE_URL": "postgresql://user:password1@localhost:5432/zogo",
        }
    )
    app = create_app(
        settings,
        auth_adapter=FakeAuth(),
        directory=FakeDirectory(),
        registry=registry,
        load_result=result,
    )
    return TestClient(app)


def _headers(token: str = "owner") -> dict[str, str]:  # noqa: S107
    return {
        "Authorization": f"Bearer {token}",
        "X-Zogo-App": "home",
    }


def _code(response: object) -> str:
    return cast(str, response.json()["error"]["code"])  # type: ignore[attr-defined]


def test_home_simulation_routes_share_ingestion_and_are_tenant_scoped() -> None:
    client = _client()
    base = f"{API_PREFIX}/home"
    created = client.post(
        f"{base}/households",
        json={"name": "Demo household", "timezone": "UTC", "region_code": "US"},
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    household_id = created.json()["household_id"]

    foreign = client.get(
        f"{base}/households/{household_id}/sensor-status",
        headers=_headers("tenant-b"),
    )
    assert foreign.status_code == 404 and _code(foreign) == "not_found"

    simulation = client.post(
        f"{base}/households/{household_id}/simulations",
        json={
            "scenario_id": "water_leak_basement_v1",
            "seed": 7,
            "failure_mode": "none",
            "auto_advance": False,
        },
        headers=_headers(),
    )
    assert simulation.status_code == 201
    simulation_id = simulation.json()["simulation_id"]
    fetched_simulation = client.get(
        f"{base}/simulations/{simulation_id}",
        headers=_headers(),
    )
    assert fetched_simulation.status_code == 200 and fetched_simulation.json()["simulated"] is True
    advanced = client.post(
        f"{base}/simulations/{simulation_id}/advance",
        json={"seconds": 60},
        headers=_headers(),
    )
    assert advanced.status_code == 200 and advanced.json()["simulated"] is True
    assert advanced.json()["emitted"] > 0

    status = client.get(
        f"{base}/households/{household_id}/sensor-status",
        headers=_headers(),
    )
    assert status.status_code == 200
    assert status.json()["sensors"] and all(
        row["simulated"] is True for row in status.json()["sensors"]
    )
    readings = client.get(
        f"{base}/sensors/{status.json()['sensors'][0]['sensor_id']}/readings",
        headers=_headers(),
    )
    assert readings.status_code == 200 and readings.json()["readings"]
    assert advanced.headers.get("X-Correlation-ID")
    incidents = client.get(
        f"{base}/households/{household_id}/incidents",
        headers=_headers(),
    )
    assert incidents.status_code == 200
    assert incidents.json()["incidents"]
    incident_id = incidents.json()["incidents"][0]["incident_id"]
    incident = client.get(f"{base}/incidents/{incident_id}", headers=_headers())
    report = client.get(f"{base}/incidents/{incident_id}/report", headers=_headers())
    invalid_filter = client.get(
        f"{base}/households/{household_id}/incidents?severity=extreme",
        headers=_headers(),
    )
    containment = client.post(
        f"{base}/incidents/{incident_id}/containment",
        headers=_headers(),
    )
    assert incident.status_code == report.status_code == 200
    assert report.json()["simulated"] is True and report.json()["complete"] is False
    assert report.json()["incident"]["incident_id"] == incident_id
    assert report.json()["readback_disclosure"] == (
        "A simulated readback verifies only simulated world state."
    )
    assert any(
        row["code"] == "not_certified_safety_system" for row in incident.json()["limitations"]
    )
    assert incident.json()["recommended_actions"] and incident.json()["signals"]
    assert invalid_filter.status_code == 422 and _code(invalid_filter) == "validation_error"
    assert containment.status_code == 503 and _code(containment) == "containment_disabled"

    tenant_b_households = client.get(f"{base}/households", headers=_headers("tenant-b"))
    assert tenant_b_households.status_code == 200
    assert tenant_b_households.json()["households"] == []


def test_simulation_scenario_is_allowlisted_and_strictly_validated() -> None:
    client = _client()
    base = f"{API_PREFIX}/home"
    household = client.post(
        f"{base}/households",
        json={"name": "Demo household", "timezone": "UTC", "region_code": "US"},
        headers=_headers(),
    ).json()
    url = f"{base}/households/{household['household_id']}/simulations"

    unknown = client.post(
        url,
        json={
            "scenario_id": "..",
            "seed": 1,
            "failure_mode": "none",
            "auto_advance": False,
        },
        headers=_headers(),
    )
    assert unknown.status_code == 422 and _code(unknown) == "scenario_unknown"

    invalid = client.post(
        url,
        json={
            "scenario_id": "water_leak_basement_v1",
            "seed": True,
            "failure_mode": "none",
            "auto_advance": False,
        },
        headers=_headers(),
    )
    assert invalid.status_code == 422 and _code(invalid) == "validation_error"


def test_home_routes_reject_client_supplied_query_scope() -> None:
    client = _client()
    base = f"{API_PREFIX}/home/households"

    foreign_tenant = client.get(
        base,
        params={"tenant_id": str(TENANT_B)},
        headers=_headers(),
    )
    client_app = client.get(
        base,
        params={"app_id": "cloud"},
        headers=_headers(),
    )

    assert foreign_tenant.status_code == 422
    assert _code(foreign_tenant) == "client_tenant_id_rejected"
    assert client_app.status_code == 422
    assert _code(client_app) == "client_app_id_rejected"


def test_advance_route_rejects_non_json_and_client_scope_body() -> None:
    client = _client()
    base = f"{API_PREFIX}/home"
    household = client.post(
        f"{base}/households",
        json={"name": "Demo household", "timezone": "UTC", "region_code": "US"},
        headers=_headers(),
    ).json()
    simulation = client.post(
        f"{base}/households/{household['household_id']}/simulations",
        json={
            "scenario_id": "water_leak_basement_v1",
            "seed": 1,
            "failure_mode": "none",
            "auto_advance": False,
        },
        headers=_headers(),
    ).json()
    url = f"{base}/simulations/{simulation['simulation_id']}/advance"

    non_json = client.post(
        url,
        content='{"seconds": 1}',
        headers={**_headers(), "Content-Type": "text/plain"},
    )
    scoped_body = client.post(
        url,
        json={"seconds": 1, "app_id": "home"},
        headers=_headers(),
    )

    assert non_json.status_code == 415
    assert _code(non_json) == "unsupported_media_type"
    assert scoped_body.status_code == 422
    assert _code(scoped_body) == "client_app_id_rejected"
