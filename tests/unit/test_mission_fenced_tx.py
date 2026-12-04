"""FencedTx, factory and provider unit tests with a recording fake session (task 7.10)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.domain.models import (
    ScopeViolationError,
    StaleLeaseError,
    ToolRegistrationError,
)
from mission_core.services import fenced_tx
from mission_core.services.fenced_tx import (
    DispatchFencedTxFactory,
    DispatchFencedTxProvider,
    FencedTx,
    db_writing_schema_gaps,
)
from sqlalchemy import text

TENANT = uuid4()


@dataclass
class Dispatch:
    dispatch_id: str = "d-1"
    lease_epoch: int = 3
    lease_owner: str = "w-1"


@dataclass
class Registration:
    name: str = "tool"
    db_writing: bool = False
    db_writing_schema: str | None = None


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def first(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def one(self) -> tuple[Any, ...]:
        return self._rows[0]


@dataclass
class FakeDb:
    """Stands in for the database row and the transaction-local settings."""

    row: tuple[int, str] | None = (3, "w-1")
    scope: tuple[str | None, str | None] = (str(TENANT), "cloud")
    statements: list[str] = field(default_factory=list)
    params: list[dict[str, Any]] = field(default_factory=list)
    outcome: str = "open"
    mutate_before_commit: Any = None


class FakeSession:
    def __init__(self, db: FakeDb) -> None:
        self.db = db

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(statement)
        self.db.statements.append(sql)
        self.db.params.append(params or {})
        if "FOR SHARE" in sql:
            return _Result([self.db.row] if self.db.row else [])
        if "current_setting" in sql:
            return _Result([self.db.scope])
        return _Result([])


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> FakeDb:
    state = FakeDb()

    @contextmanager
    def fake_scoped(engine: object, tenant_id: UUID, app_id: str) -> Iterator[FakeSession]:
        state.statements.append("SCOPE")
        state.params.append({})
        try:
            yield FakeSession(state)
        except BaseException:
            state.outcome = "rollback"
            raise
        state.outcome = "commit"

    monkeypatch.setattr(fenced_tx, "scoped_transaction", fake_scoped)
    return state


def _tx(schema: str | None = "cloud") -> FencedTx:
    return FencedTx(object(), TENANT, "cloud", Dispatch(), schema)  # type: ignore[arg-type]


def test_committed_row_with_ordered_statements(db: FakeDb) -> None:
    with _tx().begin() as session:
        session.execute(text("INSERT tool row"))
    assert db.outcome == "commit"
    assert db.statements[0] == "SCOPE"
    assert "set_config('search_path'" in db.statements[1]
    assert db.params[1] == {"search_path": "cloud, pg_temp"}
    assert "FOR SHARE" in db.statements[2]
    assert "KEY SHARE" not in db.statements[2]
    assert db.statements[3] == "INSERT tool row"
    assert "FOR SHARE" in db.statements[-1]
    assert db.params[2]["dispatch_id"] == "d-1"


@pytest.mark.parametrize("row", [None, (4, "w-1"), (3, "w-2")])
def test_stale_lease_at_open_blocks_body(db: FakeDb, row: tuple[int, str] | None) -> None:
    db.row = row
    ran = False
    with pytest.raises(StaleLeaseError):
        with _tx().begin():
            ran = True
    assert not ran
    assert db.outcome == "rollback"


def test_stale_epoch_after_reclaim_blocks_commit(db: FakeDb) -> None:
    with pytest.raises(StaleLeaseError):
        with _tx().begin():
            db.row = (4, "w-2")  # forced reclaim while the tool runs
    assert db.outcome == "rollback"


def test_changed_tenant_setting_raises_scope_violation(db: FakeDb) -> None:
    with pytest.raises(ScopeViolationError):
        with _tx().begin():
            db.scope = (str(uuid4()), "cloud")
    assert db.outcome == "rollback"


def test_changed_app_setting_raises_scope_violation(db: FakeDb) -> None:
    with pytest.raises(ScopeViolationError):
        with _tx().begin():
            db.scope = (str(TENANT), "home")
            db.row = None  # hidden by RLS: scope must win over stale
    assert db.outcome == "rollback"


def test_body_exception_rolls_back(db: FakeDb) -> None:
    with pytest.raises(RuntimeError):
        with _tx().begin():
            raise RuntimeError("tool failed")
    assert db.outcome == "rollback"


@pytest.mark.parametrize("schema", ["platform", "pg_catalog", "information_schema", "Bad", ""])
def test_invalid_schema_is_refused(schema: str) -> None:
    with pytest.raises(ToolRegistrationError):
        _tx(schema)


def test_factory_returns_context_manager_bound_to_schema(db: FakeDb) -> None:
    factory = DispatchFencedTxFactory(object(), TENANT, "cloud", Dispatch(), "cloud")  # type: ignore[arg-type]
    with factory():
        pass
    assert db.outcome == "commit"
    assert db.params[1] == {"search_path": "cloud, pg_temp"}


def test_provider_returns_none_without_db_writing() -> None:
    provider = DispatchFencedTxProvider(object(), TENANT, "cloud", Dispatch())  # type: ignore[arg-type]
    assert provider.for_registration(Registration()) is None
    assert provider.for_registration(Registration(db_writing_schema="cloud")) is None


def test_provider_returns_factory_for_db_writing_including_read_only(db: FakeDb) -> None:
    provider = DispatchFencedTxProvider(object(), TENANT, "cloud", Dispatch())  # type: ignore[arg-type]
    factory = provider.for_registration(Registration(db_writing=True, db_writing_schema="cloud"))
    assert isinstance(factory, DispatchFencedTxFactory)
    assert factory.schema == "cloud"


@pytest.mark.parametrize("schema", [None, "platform", "pg_x"])
def test_provider_refuses_db_writing_without_valid_schema(schema: str | None) -> None:
    provider = DispatchFencedTxProvider(object(), TENANT, "cloud", Dispatch())  # type: ignore[arg-type]
    with pytest.raises(ToolRegistrationError, match="cloud_graph_build"):
        provider.for_registration(
            Registration(name="cloud_graph_build", db_writing=True, db_writing_schema=schema)
        )


def test_schema_gaps_report_names() -> None:
    regs = [
        Registration(name="b", db_writing=True),
        Registration(name="a", db_writing=True, db_writing_schema="ok_schema"),
        Registration(name="c", db_writing=False),
        Registration(name="d", db_writing=True, db_writing_schema="platform"),
    ]
    assert db_writing_schema_gaps(regs) == ("b", "d")


@pytest.mark.xfail(
    strict=True,
    reason="cloud (6 tools) and status-desk (1 tool) declare db_writing without a schema",
)
def test_shipped_domain_db_writing_tools_declare_schemas() -> None:
    from zogo_cloud.manifest import cloud_tool_registrations
    from zogo_status_desk.tools.notice_publish import status_desk_notice_publish_registration

    gaps = db_writing_schema_gaps(
        [*cloud_tool_registrations(), status_desk_notice_publish_registration()]
    )
    assert gaps == ()


_FORBIDDEN_PREFIXES = ("mission_core.repositories", "platform_core.models", "platform_core.db")


def test_tool_adapter_packages_import_no_repository_or_platform_models() -> None:
    root = Path(__file__).resolve().parents[2] / "apps"
    offenders: list[str] = []
    for path in root.glob("*/domain/*/**/tools/*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            offenders += [f"{path.name}:{m}" for m in modules if m.startswith(_FORBIDDEN_PREFIXES)]
    assert offenders == []
