"""Evidence admission and document ingestion helpers."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID, uuid4

from platform_core.repositories.errors import NotFound
from platform_core.request_context import RequestContext
from platform_core.storage.adapter import StorageAdapter
from platform_core.storage.service import (
    DEFAULT_MAX_OBJECT_BYTES,
    ObjectTooLargeError,
    put_object,
)
from zogo_observability import Redactor

from mission_core.repositories.evidence import EvidenceRow


class EvidenceLabel(StrEnum):
    OBSERVED = "observed"
    REPORTED = "reported"
    INFERRED = "inferred"
    ASSUMED = "assumed"
    DISPUTED = "disputed"


@dataclass(frozen=True)
class EvidenceCandidate:
    label: EvidenceLabel
    source: str
    locator: str
    checksum: str
    payload: bytes


def checksum_payload(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def admit_evidence(candidate: EvidenceCandidate) -> EvidenceCandidate:
    if not candidate.source or not candidate.locator:
        raise ValueError("evidence_provenance_missing")
    if candidate.checksum != checksum_payload(candidate.payload):
        raise ValueError("evidence_checksum_mismatch")
    return candidate


# --------------------------------------------------------------------------------------------
# Requirement 16: EvidenceService, label rules, storage, dispute and read-time staleness.
# --------------------------------------------------------------------------------------------

EVIDENCE_PREFIX = "evidence"
SUCCEEDED = "succeeded"


class EvidenceError(Exception):
    """A rejected evidence operation. ``code`` is the stable ``error.code`` value."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class EvidenceInput:
    """Untrusted submission. The checksum is never taken from the caller."""

    label: EvidenceLabel
    source: str | None
    locator: str | None
    content: bytes | None = None
    content_type: str = "application/octet-stream"
    collector: str | None = None
    observed_at: datetime | None = None
    fresh_until: datetime | None = None
    confidence: Decimal | None = None
    classification: str | None = "untrusted"
    provenance: dict[str, Any] = field(default_factory=dict)


class EvidenceSource(Protocol):
    """Requirement 16.13: later specs add sources without changing core packages."""

    def collect(self, query: Mapping[str, Any]) -> list[EvidenceInput]: ...


class EvidenceStore(Protocol):
    tenant_id: UUID
    app_id: str

    def insert(self, row: EvidenceRow) -> None: ...

    def get(self, mission_id: UUID, evidence_id: UUID) -> EvidenceRow | None: ...

    def list_for_mission(self, mission_id: UUID) -> list[EvidenceRow]: ...

    def existing_ids(self, mission_id: UUID, evidence_ids: list[UUID]) -> set[UUID]: ...

    def tool_invocation_status(self, mission_id: UUID, invocation_id: UUID) -> str | None: ...


@dataclass(frozen=True)
class EvidenceView:
    """A stored row plus the read-time ``stale`` flag. The row itself is never changed."""

    row: EvidenceRow
    stale: bool


def is_stale(fresh_until: datetime | None, now: datetime) -> bool:
    """Requirement 16.9: stale only when ``now`` is later than ``fresh_until``."""
    return fresh_until is not None and now > fresh_until


def _supporting_ids(provenance: Mapping[str, Any]) -> list[UUID]:
    raw = provenance.get("supporting_evidence_ids")
    if not isinstance(raw, list) or not raw:
        return []
    try:
        return [UUID(str(item)) for item in raw]
    except ValueError:
        return []


def validate_admission(
    item: EvidenceInput,
    *,
    collector_tool_status: str | None,
    existing_supporting: set[UUID],
) -> None:
    """Deterministic label rules (Requirement 16.3 to 16.6). Raises ``EvidenceError``.

    ``collector_tool_status`` is the status of the tool invocation named by ``collector`` in the
    same mission, or ``None`` when there is none. ``existing_supporting`` is the subset of
    ``provenance.supporting_evidence_ids`` that exists in the same mission.
    """
    if item.label is EvidenceLabel.DISPUTED:
        raise EvidenceError("evidence_label_not_allowed")
    if item.label is not EvidenceLabel.ASSUMED and (
        not (item.source or "").strip() or not (item.locator or "").strip()
    ):
        raise EvidenceError("evidence_provenance_missing")
    if item.confidence is not None and not Decimal(0) <= item.confidence <= Decimal(1):
        raise EvidenceError("evidence_confidence_invalid")
    if item.label is EvidenceLabel.OBSERVED:
        if collector_tool_status != SUCCEEDED:
            raise EvidenceError("evidence_collector_invalid")
        if item.content is None:
            raise EvidenceError("evidence_content_required")
    elif item.label is EvidenceLabel.INFERRED:
        wanted = _supporting_ids(item.provenance)
        if not wanted or set(wanted) - existing_supporting:
            raise EvidenceError("evidence_support_missing")
    elif item.label is EvidenceLabel.ASSUMED:
        text_value = item.provenance.get("assumption_text")
        if not isinstance(text_value, str) or not text_value.strip():
            raise EvidenceError("evidence_assumption_missing")


class EvidenceService:
    """Stores, disputes and reads Evidence_Items for one tenant and app.

    The store is bound to the tenant and app, and ``ctx`` must match them, so a request cannot
    name another tenant or app. The caller owns the transaction.
    """

    def __init__(
        self,
        store: EvidenceStore,
        storage: StorageAdapter,
        *,
        max_object_bytes: int = DEFAULT_MAX_OBJECT_BYTES,
        clock: Callable[[], datetime] | None = None,
        redactor: Redactor | None = None,
    ) -> None:
        self._redactor = redactor or Redactor()
        self._store = store
        self._storage = storage
        self._max_bytes = max_object_bytes
        self._clock = clock or (lambda: datetime.now(UTC))

    def _check_scope(self, ctx: RequestContext) -> None:
        if ctx.app_id != self._store.app_id or ctx.tenant_id != self._store.tenant_id:
            raise EvidenceError("evidence_scope_mismatch")

    def add(self, ctx: RequestContext, mission_id: UUID, item: EvidenceInput) -> EvidenceRow:
        self._check_scope(ctx)
        tool_status: str | None = None
        if item.label is EvidenceLabel.OBSERVED and item.collector:
            try:
                invocation = UUID(item.collector)
            except ValueError:
                invocation = None
            if invocation is not None:
                tool_status = self._store.tool_invocation_status(mission_id, invocation)
        supporting = (
            self._store.existing_ids(mission_id, _supporting_ids(item.provenance))
            if item.label is EvidenceLabel.INFERRED
            else set()
        )
        validate_admission(item, collector_tool_status=tool_status, existing_supporting=supporting)

        evidence_id = uuid4()
        checksum: str | None = None
        content_ref: str | None = None
        if item.content is not None:
            relative_key = f"{EVIDENCE_PREFIX}/{mission_id}/{evidence_id}"
            try:
                put = put_object(
                    self._storage,
                    ctx,
                    relative_key,
                    item.content,
                    item.content_type,
                    max_bytes=self._max_bytes,
                )
            except ObjectTooLargeError:
                raise EvidenceError("payload_too_large") from None
            checksum = checksum_payload(item.content)
            if put.sha256 != checksum:
                self._discard(ctx, relative_key)
                raise EvidenceError("evidence_checksum_mismatch")
            content_ref = relative_key
        row = EvidenceRow(
            evidence_id=evidence_id,
            mission_id=mission_id,
            label=item.label.value,
            source=item.source,
            locator=item.locator,
            checksum=checksum,
            content_ref=content_ref,
            collected_at=self._clock(),
            observed_at=item.observed_at,
            fresh_until=item.fresh_until,
            confidence=item.confidence,
            classification=item.classification,
            # Stored content bytes and checksum are untouched; only the metadata is redacted.
            provenance=dict(self._redactor.redact(item.provenance)),
            collector=item.collector,
        )
        try:
            self._store.insert(row)
        except Exception:
            if content_ref is not None:
                self._discard(ctx, content_ref)
            raise
        return row

    def dispute(
        self,
        ctx: RequestContext,
        mission_id: UUID,
        evidence_id: UUID,
        reason: str,
    ) -> EvidenceRow:
        """Insert a ``disputed`` row that references the original. The original is not changed."""
        self._check_scope(ctx)
        if not reason.strip():
            raise EvidenceError("evidence_dispute_reason_required")
        original = self._store.get(mission_id, evidence_id)
        if original is None:
            raise EvidenceError("evidence_not_found")
        row = EvidenceRow(
            evidence_id=uuid4(),
            mission_id=mission_id,
            label=EvidenceLabel.DISPUTED.value,
            source=original.source,
            locator=original.locator,
            checksum=None,
            content_ref=None,
            collected_at=self._clock(),
            observed_at=None,
            fresh_until=None,
            confidence=None,
            classification=original.classification,
            provenance={
                "disputes_evidence_id": str(evidence_id),
                "reason": self._redactor.redact_text(reason),
            },
            collector=ctx.subject,
        )
        self._store.insert(row)
        return row

    def get(self, ctx: RequestContext, mission_id: UUID, evidence_id: UUID) -> EvidenceView:
        self._check_scope(ctx)
        row = self._store.get(mission_id, evidence_id)
        if row is None:
            raise EvidenceError("evidence_not_found")
        return EvidenceView(row, is_stale(row.fresh_until, self._clock()))

    def list_for_mission(self, ctx: RequestContext, mission_id: UUID) -> list[EvidenceView]:
        self._check_scope(ctx)
        now = self._clock()
        return [
            EvidenceView(row, is_stale(row.fresh_until, now))
            for row in self._store.list_for_mission(mission_id)
        ]

    def read_content(self, ctx: RequestContext, row: EvidenceRow) -> bytes:
        """Read stored bytes and verify the SHA-256 against ``checksum`` (Requirement 16.8)."""
        self._check_scope(ctx)
        if row.content_ref is None or row.checksum is None:
            raise EvidenceError("evidence_content_missing")
        try:
            data = self._storage.get(ctx, row.content_ref)
        except NotFound:
            raise EvidenceError("evidence_content_missing") from None
        if checksum_payload(data) != row.checksum:
            raise EvidenceError("evidence_checksum_mismatch")
        return data

    def collect_from(
        self,
        ctx: RequestContext,
        mission_id: UUID,
        source: EvidenceSource,
        query: Mapping[str, Any],
    ) -> list[EvidenceRow]:
        """Admit every item a source returns through the same rules as ``add``."""
        return [self.add(ctx, mission_id, item) for item in source.collect(query)]

    def _discard(self, ctx: RequestContext, relative_key: str) -> None:
        with suppress(NotFound):
            self._storage.delete(ctx, relative_key)
