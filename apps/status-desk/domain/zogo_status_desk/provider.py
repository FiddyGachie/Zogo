from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class PublishedNotice:
    notice_id: UUID
    tenant_id: UUID
    body: str
    body_sha256: str


class StatusProvider(Protocol):
    def publish(self, notice: PublishedNotice, idempotency_key: str) -> PublishedNotice: ...
    def read(self, notice_id: UUID) -> PublishedNotice | None: ...


class LocalTableStatusProvider:
    def __init__(self) -> None:
        self._rows: dict[tuple[UUID, str], PublishedNotice] = {}
        self._by_id: dict[UUID, PublishedNotice] = {}

    def publish(self, notice: PublishedNotice, idempotency_key: str) -> PublishedNotice:
        key = (notice.tenant_id, idempotency_key)
        existing = self._rows.get(key)
        if existing is not None:
            return existing
        self._rows[key] = notice
        self._by_id[notice.notice_id] = notice
        return notice

    def read(self, notice_id: UUID) -> PublishedNotice | None:
        return self._by_id.get(notice_id)
