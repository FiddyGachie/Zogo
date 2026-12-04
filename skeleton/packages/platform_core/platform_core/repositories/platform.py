"""Concrete repositories for the platform tables (Requirements 5.12, 6.1).

``AuditRepository`` is append-only: the database grants ``zogo_platform`` no UPDATE or DELETE on
``platform.audit_event``, and this class refuses both before sending a statement.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, RowMapping

from platform_core.permissions import Role
from platform_core.repositories import tables
from platform_core.repositories.base import TenantRepository
from platform_core.repositories.errors import AppendOnlyError


@dataclass(frozen=True)
class MembershipRecord:
    id: UUID
    tenant_id: UUID
    subject: str
    issuer: str
    role: Role
    created_at: datetime | None = None


@dataclass(frozen=True)
class AppInstallationRecord:
    id: UUID
    tenant_id: UUID
    app_id: str
    installed_at: datetime | None = None


@dataclass(frozen=True)
class AuditEventRecord:
    id: UUID
    tenant_id: UUID
    actor_subject: str
    action: str
    target_id: str
    correlation_id: str
    occurred_at: datetime


class MembershipRepository(TenantRepository[MembershipRecord]):
    table = tables.membership

    def _to_entity(self, row: RowMapping) -> MembershipRecord:
        return MembershipRecord(
            id=row["id"],
            tenant_id=row["tenant_id"],
            subject=row["subject"],
            issuer=row["issuer"],
            role=Role(row["role"]),
            created_at=row["created_at"],
        )

    def _to_values(self, entity: MembershipRecord) -> dict[str, Any]:
        values: dict[str, Any] = {
            "id": entity.id,
            "subject": entity.subject,
            "issuer": entity.issuer,
            "role": entity.role.value,
        }
        if entity.created_at is not None:
            values["created_at"] = entity.created_at
        return values

    def update(self, id: UUID, values: Mapping[str, object]) -> MembershipRecord | None:  # noqa: A002
        converted = {k: (v.value if isinstance(v, Role) else v) for k, v in values.items()}
        return super().update(id, converted)

    def _ordering(self) -> Sequence[ColumnElement[Any]]:
        return (self.table.c.created_at, self.table.c.id)


class AppInstallationRepository(TenantRepository[AppInstallationRecord]):
    table = tables.app_installation

    def _to_entity(self, row: RowMapping) -> AppInstallationRecord:
        return AppInstallationRecord(
            id=row["id"],
            tenant_id=row["tenant_id"],
            app_id=row["app_id"],
            installed_at=row["installed_at"],
        )

    def _to_values(self, entity: AppInstallationRecord) -> dict[str, Any]:
        values: dict[str, Any] = {"id": entity.id, "app_id": entity.app_id}
        if entity.installed_at is not None:
            values["installed_at"] = entity.installed_at
        return values

    def _ordering(self) -> Sequence[ColumnElement[Any]]:
        return (self.table.c.app_id, self.table.c.id)


class AuditRepository(TenantRepository[AuditEventRecord]):
    table = tables.audit_event

    def _to_entity(self, row: RowMapping) -> AuditEventRecord:
        return AuditEventRecord(
            id=row["id"],
            tenant_id=row["tenant_id"],
            actor_subject=row["actor_subject"],
            action=row["action"],
            target_id=row["target_id"],
            correlation_id=row["correlation_id"],
            occurred_at=row["occurred_at"],
        )

    def _to_values(self, entity: AuditEventRecord) -> dict[str, Any]:
        return {
            "id": entity.id,
            "actor_subject": entity.actor_subject,
            "action": entity.action,
            "target_id": entity.target_id,
            "correlation_id": entity.correlation_id,
            "occurred_at": entity.occurred_at,
        }

    def _ordering(self) -> Sequence[ColumnElement[Any]]:
        return (self.table.c.occurred_at, self.table.c.id)

    def update(self, id: UUID, values: Mapping[str, object]) -> AuditEventRecord | None:  # noqa: A002
        raise AppendOnlyError

    def delete(self, id: UUID) -> bool:  # noqa: A002
        raise AppendOnlyError
