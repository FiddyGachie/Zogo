"""Lease-fenced database transaction support."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol
from uuid import UUID

from agent_runtime.tools.invoker_ports import FencedTxFactory
from platform_core.db.transaction import scoped_transaction
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from mission_core.domain.models import (
    ScopeViolationError,
    StaleLeaseError,
    ToolRegistrationError,
)
from mission_core.registry.tools import validate_db_writing_schema

# Requirement 27.5 mandates FOR SHARE. A reclaim (claim_dispatch) updates lease_owner and
# lease_epoch, a NO KEY UPDATE. FOR KEY SHARE does not conflict with that, so it would not block a
# reclaim; FOR SHARE does. A reclaim waits for this transaction, and the pre-commit recheck still
# fences a reclaim that committed first.
_LOCK_DISPATCH = text(
    "SELECT lease_epoch, lease_owner FROM platform.mission_dispatch "
    "WHERE dispatch_id = :dispatch_id AND tenant_id = :tenant_id AND app_id = :app_id "
    "FOR SHARE"
)
_SET_SEARCH_PATH = text("SELECT set_config('search_path', :search_path, true)")
_READ_SCOPE = text(
    "SELECT current_setting('zogo.tenant_id', true), current_setting('zogo.app_id', true)"
)


class LeaseDispatch(Protocol):
    @property
    def dispatch_id(self) -> str: ...

    @property
    def lease_epoch(self) -> int: ...

    @property
    def lease_owner(self) -> str: ...


class FencedTx:
    """One lease-fenced, tenant and app scoped transaction for a ``db_writing`` tool."""

    def __init__(
        self,
        engine: Engine,
        tenant_id: UUID,
        app_id: str,
        dispatch: LeaseDispatch,
        schema: str | None = None,
    ) -> None:
        if schema is not None:
            validate_db_writing_schema(schema)
        self.engine = engine
        self.tenant_id = tenant_id
        self.app_id = app_id
        self.dispatch = dispatch
        self.schema = schema

    def _check_lease(self, session: Session) -> None:
        row = session.execute(
            _LOCK_DISPATCH,
            {
                "dispatch_id": str(self.dispatch.dispatch_id),
                "tenant_id": str(self.tenant_id),
                "app_id": self.app_id,
            },
        ).first()
        if (
            row is None
            or int(row[0]) != self.dispatch.lease_epoch
            or row[1] != self.dispatch.lease_owner
        ):
            raise StaleLeaseError("dispatch lease epoch or owner is stale")

    def _check_scope(self, session: Session) -> None:
        row = session.execute(_READ_SCOPE).one()
        if row[0] != str(self.tenant_id) or row[1] != self.app_id:
            raise ScopeViolationError("tenant or app setting changed during the transaction")

    @contextmanager
    def begin(self) -> Iterator[Session]:
        # scoped_transaction sets zogo.tenant_id and zogo.app_id (local) as the first statements
        # and commits only when this generator returns, so the checks below run before commit.
        with scoped_transaction(self.engine, self.tenant_id, self.app_id) as session:
            if self.schema is not None:
                # pg_temp is listed last so temporary objects cannot shadow schema objects.
                session.execute(_SET_SEARCH_PATH, {"search_path": f"{self.schema}, pg_temp"})
            self._check_lease(session)
            yield session
            # Scope first: a changed setting would hide the dispatch row behind RLS.
            self._check_scope(session)
            self._check_lease(session)


class DispatchFencedTxFactory:
    """Callable bound to one claimed Dispatch_Record and one declared schema (R27.4)."""

    def __init__(
        self,
        engine: Engine,
        tenant_id: UUID,
        app_id: str,
        dispatch: LeaseDispatch,
        schema: str,
    ) -> None:
        validate_db_writing_schema(schema)
        self._engine = engine
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._dispatch = dispatch
        self.schema = schema

    def __call__(self) -> AbstractContextManager[Session]:
        return FencedTx(
            self._engine, self._tenant_id, self._app_id, self._dispatch, self.schema
        ).begin()


class DispatchFencedTxProvider:
    """``FencedTxProvider`` for one claimed Dispatch_Record (R27.9)."""

    def __init__(
        self, engine: Engine, tenant_id: UUID, app_id: str, dispatch: LeaseDispatch
    ) -> None:
        self._engine = engine
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._dispatch = dispatch

    def for_registration(self, registration: object) -> FencedTxFactory | None:
        if not getattr(registration, "db_writing", False):
            return None
        name = str(getattr(registration, "name", "?"))
        schema = getattr(registration, "db_writing_schema", None)
        if not isinstance(schema, str):
            raise ToolRegistrationError(f"db_writing tool {name} declares no db_writing_schema")
        try:
            return DispatchFencedTxFactory(
                self._engine, self._tenant_id, self._app_id, self._dispatch, schema
            )
        except ToolRegistrationError as exc:
            raise ToolRegistrationError(
                f"db_writing tool {name} declares an invalid db_writing_schema"
            ) from exc


def db_writing_schema_gaps(registrations: Iterable[object]) -> tuple[str, ...]:
    """Names of ``db_writing`` registrations without a valid schema, for a startup check."""

    gaps: list[str] = []
    for registration in registrations:
        if not getattr(registration, "db_writing", False):
            continue
        schema = getattr(registration, "db_writing_schema", None)
        try:
            if not isinstance(schema, str):
                raise ToolRegistrationError("missing")
            validate_db_writing_schema(schema)
        except ToolRegistrationError:
            gaps.append(str(getattr(registration, "name", "?")))
    return tuple(sorted(gaps))
