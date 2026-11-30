"""Unit tests for the mission worker entrypoint (task 15.1). No database connection is made."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from platform_core.db import AppEngines, UnknownAppError
from platform_core.registry.loader import EntryPointLike
from sqlalchemy import Engine
from zogo_worker import unit_of_work as uow_module
from zogo_worker.main import build_runtime, main
from zogo_worker.unit_of_work import WorkUnit, unit_of_work

DB_URL = "postgresql://zogo_platform:pw-platform@localhost:5432/zogo"


def _env(**overrides: str) -> dict[str, str]:
    env = {"ZOGO_ENV": "test", "ZOGO_AUTH_MODE": "local_test", "ZOGO_DATABASE_URL": DB_URL}
    env.update(overrides)
    return env


def _no_apps(group: str) -> list[EntryPointLike]:
    return []


def _no_role_check(engines: AppEngines) -> None:
    return None


def test_valid_configuration_builds_runtime_and_main_returns_zero(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="zogo_worker.main"):
        code = main(_env(), discover=_no_apps, check_roles=_no_role_check)
    assert code == 0
    assert "worker ready" in caplog.text


def test_runtime_runs_policy_startup_checks_before_claiming() -> None:
    runtime = build_runtime(_env(), discover=_no_apps, check_roles=_no_role_check)
    try:
        assert runtime.policy_startup.disabled_tools == frozenset()
        assert runtime.policy_startup.quarantined_rules == frozenset()
    finally:
        runtime.engines.dispose()


@pytest.mark.parametrize(
    ("poll", "lease"),
    [("5", "10"), ("30", "60"), ("10", "20")],
)
def test_lease_not_greater_than_twice_poll_exits_naming_both_variables(
    poll: str, lease: str, caplog: pytest.LogCaptureFixture
) -> None:
    env = _env(ZOGO_WORKER_POLL_INTERVAL_SECONDS=poll, ZOGO_WORKER_LEASE_SECONDS=lease)
    with pytest.raises(SystemExit) as info:
        build_runtime(env, discover=_no_apps, check_roles=_no_role_check)
    assert info.value.code == 1
    assert "ZOGO_WORKER_LEASE_SECONDS" in caplog.text
    assert "ZOGO_WORKER_POLL_INTERVAL_SECONDS" in caplog.text


@pytest.mark.parametrize(
    "override",
    [
        {"ZOGO_WORKER_POLL_INTERVAL_SECONDS": "0"},
        {"ZOGO_WORKER_POLL_INTERVAL_SECONDS": "61"},
        {"ZOGO_WORKER_LEASE_SECONDS": "9"},
        {"ZOGO_WORKER_LEASE_SECONDS": "901"},
        {"ZOGO_ENV": "nowhere"},
    ],
)
def test_out_of_range_or_invalid_settings_exit_non_zero(override: dict[str, str]) -> None:
    with pytest.raises(SystemExit) as info:
        build_runtime(_env(**override), discover=_no_apps, check_roles=_no_role_check)
    assert info.value.code == 1


def test_app_loading_failure_exits_non_zero_and_names_the_distribution(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Boom:
        name = "broken"
        group = "zogo.apps"

        class dist:  # noqa: N801 - mimics the distribution attribute
            name = "zogo-broken"

        def load(self) -> object:
            raise RuntimeError("import failed")

    with pytest.raises(SystemExit) as info:
        build_runtime(_env(), discover=lambda group: [Boom()], check_roles=_no_role_check)
    assert info.value.code == 1
    assert "zogo-broken" in caplog.text


def test_role_check_failure_propagates_as_non_zero_exit() -> None:
    def refuse(engines: AppEngines) -> None:
        raise SystemExit(1)

    with pytest.raises(SystemExit) as info:
        build_runtime(_env(), discover=_no_apps, check_roles=refuse)
    assert info.value.code == 1


class _FakeEngines:
    def __init__(self, engine: object) -> None:
        self.engine = engine
        self.requested: list[str] = []

    def for_app(self, app_id: str) -> Engine:
        self.requested.append(app_id)
        if app_id != "cloud":
            raise UnknownAppError(app_id)
        return self.engine  # type: ignore[return-value]


def test_unit_of_work_uses_the_app_engine_and_the_persisted_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, object]] = []
    events: list[str] = []

    @contextmanager
    def fake_tenant_transaction(engine: object, ctx: object) -> Iterator[str]:
        calls.append((engine, ctx))
        events.append("begin")
        try:
            yield "session"
        finally:
            events.append("end")

    monkeypatch.setattr(uow_module, "tenant_transaction", fake_tenant_transaction)
    engine = object()
    engines = _FakeEngines(engine)
    unit = WorkUnit(tenant_id=uuid4(), app_id="cloud")
    with unit_of_work(engines, unit) as session:  # type: ignore[arg-type]
        events.append(f"inside:{session}")
    assert calls == [(engine, unit)]
    assert events == ["begin", "inside:session", "end"]


def test_each_unit_gets_its_own_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[object] = []

    @contextmanager
    def fake_tenant_transaction(engine: object, ctx: object) -> Iterator[None]:
        opened.append(ctx)
        yield

    monkeypatch.setattr(uow_module, "tenant_transaction", fake_tenant_transaction)
    engines = _FakeEngines(object())
    first, second = WorkUnit(uuid4(), "cloud"), WorkUnit(uuid4(), "cloud")
    for unit in (first, second):
        with unit_of_work(engines, unit):  # type: ignore[arg-type]
            pass
    assert opened == [first, second]


def test_unit_for_unknown_app_fails_before_any_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run(engine: object, ctx: object) -> None:
        raise AssertionError("transaction opened for an unknown app")

    monkeypatch.setattr(uow_module, "tenant_transaction", must_not_run)
    with pytest.raises(UnknownAppError):
        with unit_of_work(_FakeEngines(object()), WorkUnit(uuid4(), "ghost")):  # type: ignore[arg-type]
            pass
