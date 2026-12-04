"""Order-independence for the integration suite.

``test_migration_integration.py`` runs ``alembic downgrade base`` and ``upgrade head``, which
removes the demo seed data. Every other integration module therefore gets a module-scoped
fixture that migrates to head (no-op when current) and re-runs the idempotent, environment
guarded seed before its tests. The migration module manages its own schema and is excluded, but
it reseeds in its teardown so later runs start from a seeded database.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest
from platform_core.db.engine import normalize_database_url

from tests.integration_support import (
    ADMIN_URL,
    DEFAULT_TEST_TIMEOUT_SECONDS,
    MIGRATION_TEST_TIMEOUT_SECONDS,
    ROUNDTRIP_ENV,
    ROUNDTRIP_MARKER,
    SELF_MANAGED_MODULES,
    create_test_engine,
    install_server_timeouts,
    migrate_and_seed,
    new_demo_tenant,
)

_HERE = Path(__file__).resolve().parent

# Server-side statement/lock/idle-in-transaction timeouts on every engine of this process.
install_server_timeouts()


def _roundtrips_requested(config: pytest.Config) -> bool:
    if os.environ.get(ROUNDTRIP_ENV) == "1":
        return True
    return ROUNDTRIP_MARKER in str(config.getoption("markexpr", default="") or "")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Deselect destructive round trips by default; set the per-test timeout.

    Tests marked ``migration_roundtrip`` run Alembic downgrade/upgrade. They run only with
    ``-m migration_roundtrip`` or ``ZOGO_RUN_MIGRATION_ROUNDTRIPS=1``.

    Timeout: pytest-timeout's ``thread`` method is the only one that works on Windows (no
    SIGALRM), and it ends the whole pytest process, not just the hung test. A hang therefore must
    never reach it: Alembic runs with server lock/statement timeouts
    (skeleton/migrations/env.py), its
    subprocess is killed after ALEMBIC_TIMEOUT_SECONDS, and every test engine is disposed before
    it starts. The thread timeout is the last resort and dumps every thread's stack.
    A test that carries its own ``timeout`` marker keeps it. The migration module is slower
    over a pooler, so it gets a longer limit.
    """
    if not _roundtrips_requested(config):
        kept: list[pytest.Item] = []
        dropped: list[pytest.Item] = []
        for item in items:
            in_here = _HERE in Path(str(item.path)).resolve().parents
            marked = item.get_closest_marker(ROUNDTRIP_MARKER) is not None
            (dropped if in_here and marked else kept).append(item)
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = kept
    for item in items:
        if _HERE not in Path(str(item.path)).resolve().parents:
            continue  # this hook also receives items collected elsewhere
        if item.get_closest_marker("timeout") is not None:
            continue
        long = item.path.stem in SELF_MANAGED_MODULES
        seconds = MIGRATION_TEST_TIMEOUT_SECONDS if long else DEFAULT_TEST_TIMEOUT_SECONDS
        item.add_marker(pytest.mark.timeout(seconds, method="thread"))


@pytest.fixture
def demo_tenant() -> Iterator[UUID]:
    """A random tenant that already exists as a demo ``platform.tenant`` row.

    Use it instead of a bare ``uuid4()`` for any test that writes tenant-scoped rows: tables such
    as ``platform.audit_event`` reference ``platform.tenant``.
    """
    url = os.environ.get(ADMIN_URL, "").strip()
    if not url:
        pytest.fail(f"{ADMIN_URL} is not set; these integration tests require it", pytrace=False)
    engine = create_test_engine(
        normalize_database_url(url, variable=ADMIN_URL), hide_parameters=True
    )
    try:
        yield new_demo_tenant(engine)
    finally:
        engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def _migrated_and_seeded(request: pytest.FixtureRequest) -> Iterator[None]:
    if request.module.__name__.rsplit(".", 1)[-1] not in SELF_MANAGED_MODULES:
        migrate_and_seed()
    yield
