"""Generic tenant-scoped repository (Requirements 6.1, 6.3, 6.4, 6.7).

Every SELECT, UPDATE and DELETE gets ``table.c.tenant_id == ctx.tenant_id`` through ``_scope``.
INSERT takes ``tenant_id`` from the Request_Context. A caller-supplied ``tenant_id`` that differs
raises ``TenantMismatchError`` before any statement is executed. A lookup returns ``None`` for a
missing row and for another tenant's row alike, so callers cannot tell the two apart.

PostgreSQL Row Level Security enforces the same boundary independently (Requirement 7); this
layer is the application-code half of that defence in depth.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Final, Protocol, TypeVar
from uuid import UUID

from sqlalchemy import ColumnElement, Delete, RowMapping, Select, Table, Update, delete, insert
from sqlalchemy import select as sa_select
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

from platform_core.repositories.errors import InvalidPageError, NotFound, TenantMismatchError
from platform_core.request_context import RequestContext

DEFAULT_PAGE_SIZE: Final = 50
MAX_PAGE_SIZE: Final = 200
_IMMUTABLE_COLUMNS: Final = frozenset({"id", "tenant_id"})


class TenantOwnedEntity(Protocol):
    """A row object that carries its own identifier and tenant."""

    @property
    def id(self) -> UUID: ...

    @property
    def tenant_id(self) -> UUID: ...


_Stmt = TypeVar("_Stmt", Select[Any], Update, Delete)


def validate_page(limit: int, offset: int) -> None:
    """Raise ``InvalidPageError`` unless ``1 <= limit <= 200`` and ``offset >= 0`` (R6.7)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_PAGE_SIZE:
        raise InvalidPageError("limit")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise InvalidPageError("offset")


def require_found[T: TenantOwnedEntity](entity: T | None) -> T:
    """Return ``entity`` or raise ``NotFound`` (404 ``not_found``), the same for both causes."""
    if entity is None:
        raise NotFound
    return entity


class TenantRepository[T: TenantOwnedEntity](ABC):
    """Base class for repositories of one Tenant_Owned_Entity table."""

    table: ClassVar[Table]

    def __init__(self, ctx: RequestContext, session: Session) -> None:
        if not isinstance(ctx.tenant_id, UUID):
            raise TypeError("ctx.tenant_id must be a UUID")
        self._ctx = ctx
        self._session = session

    @abstractmethod
    def _to_entity(self, row: RowMapping) -> T:
        """Build an entity from a result row."""

    @abstractmethod
    def _to_values(self, entity: T) -> dict[str, Any]:
        """Column values to insert, without ``tenant_id``. Omit columns that use a default."""

    def _ordering(self) -> Sequence[ColumnElement[Any]]:
        return (self.table.c.id,)

    def _scope(self, stmt: _Stmt) -> _Stmt:
        """Add the tenant predicate. The only place a statement is scoped."""
        return stmt.where(self.table.c.tenant_id == self._ctx.tenant_id)

    def _check_tenant(self, supplied: UUID | None) -> None:
        if supplied is not None and supplied != self._ctx.tenant_id:
            raise TenantMismatchError

    def get(self, id: UUID) -> T | None:  # noqa: A002 - the design names the parameter ``id``
        stmt = self._scope(sa_select(self.table).where(self.table.c.id == id))
        row = self._session.execute(stmt).mappings().first()
        return None if row is None else self._to_entity(row)

    def list(self, *, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> Sequence[T]:
        validate_page(limit, offset)
        stmt = self._scope(sa_select(self.table))
        stmt = stmt.order_by(*self._ordering()).limit(limit).offset(offset)
        return [self._to_entity(row) for row in self._session.execute(stmt).mappings()]

    def add(self, entity: T) -> T:
        self._check_tenant(entity.tenant_id)
        values = self._to_values(entity)
        values.pop("tenant_id", None)
        values["tenant_id"] = self._ctx.tenant_id
        stmt = insert(self.table).values(**values).returning(self.table)
        row = self._session.execute(stmt).mappings().one()
        return self._to_entity(row)

    def update(self, id: UUID, values: Mapping[str, object]) -> T | None:  # noqa: A002
        if "tenant_id" in values:
            supplied = values["tenant_id"]
            if not isinstance(supplied, UUID):
                raise TypeError("tenant_id must be a UUID")
            self._check_tenant(supplied)
        changes = {k: v for k, v in values.items() if k not in _IMMUTABLE_COLUMNS}
        if "id" in values:
            raise ValueError("id cannot be updated")
        unknown = set(changes) - set(self.table.c.keys())
        if unknown:
            raise ValueError("unknown column in update")
        if not changes:
            return self.get(id)
        stmt = self._scope(sa_update(self.table).where(self.table.c.id == id))
        stmt = stmt.values(**changes).returning(self.table)
        row = self._session.execute(stmt).mappings().first()
        return None if row is None else self._to_entity(row)

    def delete(self, id: UUID) -> bool:  # noqa: A002
        scoped = self._scope(delete(self.table).where(self.table.c.id == id))
        return self._session.execute(scoped.returning(self.table.c.id)).first() is not None
