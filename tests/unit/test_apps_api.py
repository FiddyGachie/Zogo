"""App manifests, startup loading and the app routes (task 10.2). No database, fakes only."""

from __future__ import annotations

import base64
import os
import tomllib
from collections.abc import Iterator, Sequence
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from platform_core.auth import Identity
from platform_core.permissions import Role
from platform_core.registry import AppDefinition, AppRegistry, ManifestError
from platform_core.tenant_resolution import Membership
from zogo_api import main as api_main
from zogo_api.errors import ErrorEnvelope
from zogo_api.main import API_PREFIX, create_app, load_app_registry
from zogo_api.settings import Settings, load_settings

from tests.fixture_apps import FIXTURE_APP_ID, FIXTURE_DIR, fixture_entry_points

ROOT = Path(__file__).resolve().parents[2]
TENANT_A, TENANT_B = uuid4(), uuid4()
DB_URL = "postgresql://user:password1@localhost:5432/zogo"
PRODUCTION_ENV = {
    "ZOGO_ENV": "production",
    "ZOGO_AUTH_MODE": "oidc",
    "ZOGO_OIDC_ISSUER": "https://issuer.example",
    "ZOGO_OIDC_AUDIENCE": "zogo",
    "ZOGO_DATABASE_URL": "postgresql://user:long-password-1@localhost:5432/zogo",
}
MODULES: dict[str, object] = {"demo_routes": object()}


def settings_for(env: str) -> Settings:
    if env in {"local", "test"}:
        return load_settings(
            {"ZOGO_ENV": env, "ZOGO_AUTH_MODE": "local_test", "ZOGO_DATABASE_URL": DB_URL}
        )
    return load_settings({**PRODUCTION_ENV, "ZOGO_ENV": env})


class FakeAuth:
    async def authenticate(self, bearer_token: str) -> Identity:
        return Identity(subject=bearer_token, issuer="zogo-local")


class FakeDirectory:
    def __init__(self) -> None:
        self.members = {
            "owner": [Membership(TENANT_A, "Alpha", Role.OWNER)],
            "viewer": [Membership(TENANT_A, "Alpha", Role.VIEWER)],
            "beta": [Membership(TENANT_B, "Beta", Role.MEMBER)],
        }
        # "ghost" is installed but not registered in the process: it must not be listed.
        self.apps: dict[UUID, list[str]] = {TENANT_A: ["cloud", "ghost"], TENANT_B: ["home"]}

    def memberships(self, issuer: str, subject: str) -> Sequence[Membership]:
        return self.members.get(subject, [])

    def installed_apps(self, tenant_id: UUID) -> Sequence[str]:
        return self.apps.get(tenant_id, [])


def demo_manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "manifest_version": 1,
        "app_id": "demo_app",
        "display_name": "Demo",
        "description": "d",
        "modules": ["demo_routes"],
        "required_permissions": [],
        "storage_prefix": "demo_app/",
    }
    base.update(overrides)
    return base


def make_client(env: str = "test") -> tuple[TestClient, AppRegistry]:
    registry, result = load_app_registry()
    assert result.ok
    old = os.environ.get("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY")
    os.environ["ZOGO_CLOUD_SECRET_FINGERPRINT_KEY"] = base64.b64encode(b"x" * 32).decode()
    try:
        app = create_app(
            settings_for(env),
            auth_adapter=FakeAuth(),
            directory=FakeDirectory(),
            registry=registry,
            load_result=result,
            registration_modules=MODULES,
        )
    finally:
        if old is None:
            os.environ.pop("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", None)
        else:
            os.environ["ZOGO_CLOUD_SECRET_FINGERPRINT_KEY"] = old
    return TestClient(app), registry


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def code_of(response_json: object) -> str:
    return ErrorEnvelope.model_validate(response_json).error.code


# ---------------------------------------------------------------- manifests and discovery


def test_cloud_and_home_are_discovered_from_installed_entry_points() -> None:
    registry, result = load_app_registry()
    assert result.ok
    assert {"cloud", "home"} <= set(registry.app_ids())  # other discovered apps allowed (R8.10)
    assert {"cloud", "home"} <= set(result.loaded)
    cloud, home = registry.get("cloud"), registry.get("home")
    assert cloud is not None and home is not None
    assert cloud.storage_prefix == "cloud/" and home.storage_prefix == "home/"
    assert len(cloud.modules) == 6 and len(home.modules) == 7
    assert len(home.required_permissions) == 6
    for app_id in ("cloud", "home"):
        definition = registry.get_definition(app_id)
        assert definition is not None
        domain = ROOT / "apps" / f"zogo-{app_id}" / "domain"
        assert definition.env_template == domain / "env.example"


@pytest.mark.parametrize(
    ("app_id", "target"),
    [("cloud", "zogo_cloud.app:get_app"), ("home", "zogo_home.manifest:get_app_definition")],
)
def test_apps_declare_their_entry_point_in_their_own_pyproject(app_id: str, target: str) -> None:
    pyproject = ROOT / "apps" / f"zogo-{app_id}" / "domain" / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text("utf-8"))
    assert data["project"]["entry-points"]["zogo.apps"] == {app_id: target}


def test_composition_root_supplies_nothing_in_the_reference_set() -> None:
    from app_modules import composition_root_definitions

    assert composition_root_definitions() == []


def test_third_app_registers_with_no_core_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(FIXTURE_DIR))
    registry, result = load_app_registry(discover=fixture_entry_points)
    assert result.ok and result.loaded == (FIXTURE_APP_ID,)
    definition = registry.get_definition(FIXTURE_APP_ID)
    assert definition is not None and definition.env_template.parent == FIXTURE_DIR
    for tree in ("skeleton/packages", "skeleton/api"):
        for file in (ROOT / tree).rglob("*.py"):
            assert FIXTURE_APP_ID not in file.read_text("utf-8"), file
    assert FIXTURE_APP_ID not in (ROOT / ".env.example").read_text("utf-8").lower()


def test_load_failures_are_collected_and_exit_non_zero(
    capfd: pytest.CaptureFixture[str], restore_root_logging: None
) -> None:
    class Boom:
        name = "broken"
        group = "zogo.apps"

        class dist:  # noqa: N801 - mimics the distribution attribute
            name = "zogo-broken"

        def load(self) -> object:
            raise RuntimeError("import failed")

    api_main.configure_logging()
    _, result = load_app_registry(discover=lambda group: [Boom()])
    assert not result.ok
    with pytest.raises(SystemExit) as info:
        api_main.exit_on_load_failures(result)
    assert info.value.code == 1
    err = capfd.readouterr().err
    assert "zogo-broken" in err and "broken" in err and "RuntimeError" in err


def test_invalid_composition_root_definition_exits_before_binding(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    restore_root_logging: None,
    tmp_path: Path,
) -> None:
    env = tmp_path / "env.example"
    env.write_text("# x\n", encoding="utf-8")
    bad = AppDefinition(demo_manifest(manifest_version=9), MODULES, env)
    monkeypatch.setattr(api_main, "composition_root_definitions", lambda: [bad])
    for name, value in {
        "ZOGO_ENV": "test",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": DB_URL,
    }.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as info:
        api_main.create_app_from_env()
    assert info.value.code != 0
    err = capfd.readouterr().err
    assert "skeleton/api/app_modules.py" in err and "unsupported_manifest_version" in err


def test_missing_per_app_variables_exit_naming_them_without_values(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    restore_root_logging: None,
) -> None:
    for name, value in {
        "ZOGO_ENV": "test",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": DB_URL,
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD": "canary-value-1234",
    }.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as info:
        api_main.create_app_from_env()  # exits before any engine is created
    assert info.value.code != 0
    err = capfd.readouterr().err
    for name in (
        "ZOGO_DATABASE_URL_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_CLOUD",
        "ZOGO_DATABASE_URL_HOME",
        "ZOGO_STORAGE_ACCESS_KEY_HOME",
    ):
        assert name in err
    assert "ZOGO_STORAGE_ACCESS_KEY_CLOUD" not in err
    assert "canary-value-1234" not in err


@pytest.fixture
def restore_root_logging() -> Iterator[None]:
    import logging

    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


# ---------------------------------------------------------------- GET /apps


def test_list_apps_returns_only_registered_and_installed_apps() -> None:
    client, _ = make_client()
    response = client.get(f"{API_PREFIX}/apps", headers=auth("owner"))
    assert response.status_code == 200
    assert response.json() == [
        {"app_id": "cloud", "display_name": "ZOGO Cloud", "manifest_version": 1}
    ]
    other = client.get(f"{API_PREFIX}/apps", headers=auth("beta")).json()
    assert [a["app_id"] for a in other] == ["home"]


def test_list_apps_allows_viewers_and_requires_authentication() -> None:
    client, _ = make_client()
    assert client.get(f"{API_PREFIX}/apps", headers=auth("viewer")).status_code == 200
    assert client.get(f"{API_PREFIX}/apps").status_code == 401


def test_loader_result_is_kept_for_the_readiness_check() -> None:
    client, _ = make_client()
    result = client.app.state.app_load_result  # type: ignore[attr-defined]
    assert result.ok and {"cloud", "home"} <= set(result.loaded)


# ---------------------------------------------------------------- POST /apps/registrations


@pytest.mark.parametrize("env", ["local", "test"])
def test_registration_creates_and_conflicts(env: str) -> None:
    client, registry = make_client(env)
    url = f"{API_PREFIX}/apps/registrations"
    created = client.post(url, json=demo_manifest(), headers=auth("owner"))
    assert created.status_code == 201
    assert created.json() == {"app_id": "demo_app", "display_name": "Demo", "manifest_version": 1}
    assert registry.get("demo_app") is not None
    duplicate = client.post(url, json=demo_manifest(), headers=auth("owner"))
    assert duplicate.status_code == 409 and code_of(duplicate.json()) == "duplicate_app_id"


def test_registration_rejects_bad_manifests_with_422_and_paths_only() -> None:
    client, registry = make_client()
    url = f"{API_PREFIX}/apps/registrations"
    unknown_field = client.post(url, json=demo_manifest(extra_field="x"), headers=auth("owner"))
    assert unknown_field.status_code == 422
    body = ErrorEnvelope.model_validate(unknown_field.json()).error
    assert body.code == "invalid_manifest" and body.details == [{"path": "extra_field"}]
    version = client.post(url, json=demo_manifest(manifest_version=7), headers=auth("owner"))
    assert code_of(version.json()) == "unsupported_manifest_version" and version.status_code == 422
    module = client.post(url, json=demo_manifest(modules=["evil"]), headers=auth("owner"))
    assert code_of(module.json()) == "unknown_module" and module.status_code == 422
    forbidden = {"password": "hunter2-canary"}  # noqa: S105
    secret = client.post(url, json={**demo_manifest(), **forbidden}, headers=auth("owner"))
    assert secret.status_code == 422 and "hunter2" not in secret.text
    assert client.post(url, json=["not", "a", "mapping"], headers=auth("owner")).status_code == 422
    assert registry.get("demo_app") is None


def test_registration_requires_the_install_permission() -> None:
    client, registry = make_client()
    response = client.post(
        f"{API_PREFIX}/apps/registrations", json=demo_manifest(), headers=auth("viewer")
    )
    assert response.status_code == 403 and code_of(response.json()) == "forbidden"
    assert registry.get("demo_app") is None


@pytest.mark.parametrize("env", ["staging", "production"])
def test_registration_is_not_mounted_outside_local_and_test(env: str) -> None:
    client, registry = make_client(env)
    url = f"{API_PREFIX}/apps/registrations"
    for headers in (auth("owner"), {}):
        response = client.post(url, json=demo_manifest(), headers=headers)
        assert response.status_code == 404 and code_of(response.json()) == "not_found"
    assert registry.get("demo_app") is None
    assert client.get(f"{API_PREFIX}/apps", headers=auth("owner")).status_code == 200


def test_manifest_error_mapping_is_total() -> None:
    from zogo_api.routes.apps import manifest_api_error

    for code, status in [
        ("invalid_manifest", 422),
        ("unsupported_manifest_version", 422),
        ("unknown_module", 422),
        ("duplicate_app_id", 409),
    ]:
        error = manifest_api_error(ManifestError(code, ["x"]))  # type: ignore[arg-type]
        assert error.status_code == status and error.code == code
