"""Unit tests for EvidenceService (task 9.1, Requirement 16) with fakes and in-memory storage."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from mission_core.repositories.evidence import EvidenceRow
from mission_core.services.evidence_service import (
    EvidenceError,
    EvidenceInput,
    EvidenceLabel,
    EvidenceService,
    checksum_payload,
    is_stale,
)
from platform_core.permissions import Role
from platform_core.request_context import RequestContext
from platform_core.storage.memory import InMemoryStorageAdapter

TENANT = uuid4()
MISSION = uuid4()
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _ctx(tenant: UUID = TENANT, app: str = "cloud") -> RequestContext:
    return RequestContext("sub", "iss", tenant, "t", app, Role.MEMBER, "corr")


class FakeStore:
    def __init__(self, tenant_id: UUID = TENANT, app_id: str = "cloud") -> None:
        self.tenant_id = tenant_id
        self.app_id = app_id
        self.rows: dict[UUID, EvidenceRow] = {}
        self.tools: dict[UUID, str] = {}
        self.fail_insert = False

    def insert(self, row: EvidenceRow) -> None:
        if self.fail_insert:
            raise RuntimeError("db down")
        self.rows[row.evidence_id] = row

    def get(self, mission_id: UUID, evidence_id: UUID) -> EvidenceRow | None:
        row = self.rows.get(evidence_id)
        return row if row is not None and row.mission_id == mission_id else None

    def list_for_mission(self, mission_id: UUID) -> list[EvidenceRow]:
        return [r for r in self.rows.values() if r.mission_id == mission_id]

    def existing_ids(self, mission_id: UUID, evidence_ids: list[UUID]) -> set[UUID]:
        return {e for e in evidence_ids if self.get(mission_id, e) is not None}

    def tool_invocation_status(self, mission_id: UUID, invocation_id: UUID) -> str | None:
        return self.tools.get(invocation_id)


def _service(
    store: FakeStore | None = None, storage: InMemoryStorageAdapter | None = None, **kw: Any
) -> tuple[EvidenceService, FakeStore, InMemoryStorageAdapter]:
    store = store or FakeStore()
    storage = storage or InMemoryStorageAdapter()
    return EvidenceService(store, storage, clock=lambda: NOW, **kw), store, storage


def _observed(store: FakeStore, content: bytes = b"cpu=93") -> EvidenceInput:
    tool = uuid4()
    store.tools[tool] = "succeeded"
    return EvidenceInput(
        EvidenceLabel.OBSERVED, "metrics", "/api/cpu", content, collector=str(tool)
    )


def test_observed_stores_content_under_prefix_with_engine_checksum() -> None:
    svc, store, storage = _service()
    row = svc.add(_ctx(), MISSION, _observed(store))
    assert row.checksum == checksum_payload(b"cpu=93")
    assert row.content_ref == f"evidence/{MISSION}/{row.evidence_id}"
    assert storage.get(_ctx(), row.content_ref) == b"cpu=93"
    assert svc.read_content(_ctx(), row) == b"cpu=93"
    assert store.rows[row.evidence_id] == row


def test_observed_requires_succeeded_tool_invocation() -> None:
    svc, store, storage = _service()
    item = _observed(store)
    store.tools[UUID(item.collector or "")] = "failed"
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, item)
    assert caught.value.code == "evidence_collector_invalid"
    assert store.rows == {}
    assert storage._objects == {}


@pytest.mark.parametrize("collector", [None, "not-a-uuid", str(uuid4())])
def test_observed_rejects_missing_or_unknown_collector(collector: str | None) -> None:
    svc, store, _ = _service()
    item = EvidenceInput(EvidenceLabel.OBSERVED, "s", "l", b"x", collector=collector)
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, item)
    assert caught.value.code == "evidence_collector_invalid"
    assert store.rows == {}


def test_observed_requires_content() -> None:
    svc, store, _ = _service()
    item = replace(_observed(store), content=None)
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, item)
    assert caught.value.code == "evidence_content_required"


@pytest.mark.parametrize(
    "label", [EvidenceLabel.OBSERVED, EvidenceLabel.REPORTED, EvidenceLabel.INFERRED]
)
@pytest.mark.parametrize(
    ("source", "locator"), [("", "l"), ("s", ""), (None, "l"), ("s", None), ("  ", "l")]
)
def test_missing_provenance_stores_no_row_and_no_object(
    label: EvidenceLabel, source: str | None, locator: str | None
) -> None:
    svc, store, storage = _service()
    item = EvidenceInput(label, source, locator, b"x", collector=str(uuid4()))
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, item)
    assert caught.value.code == "evidence_provenance_missing"
    assert store.rows == {}
    assert storage._objects == {}


def test_reported_needs_only_source_and_locator() -> None:
    svc, store, _ = _service()
    row = svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.REPORTED, "ticket", "T-1"))
    assert row.label == "reported"
    assert row.checksum is None
    assert row.content_ref is None
    assert row.evidence_id in store.rows


def test_inferred_needs_existing_supporting_evidence_of_same_mission() -> None:
    svc, store, _ = _service()
    base = svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.REPORTED, "s", "l"))
    other = svc.add(_ctx(), uuid4(), EvidenceInput(EvidenceLabel.REPORTED, "s", "l"))
    ok = EvidenceInput(
        EvidenceLabel.INFERRED,
        "model",
        "x",
        provenance={"supporting_evidence_ids": [str(base.evidence_id)]},
    )
    assert svc.add(_ctx(), MISSION, ok).label == "inferred"
    bad_provenance: list[dict[str, Any]] = [
        {},
        {"supporting_evidence_ids": []},
        {"supporting_evidence_ids": [str(uuid4())]},
        {"supporting_evidence_ids": [str(other.evidence_id)]},
        {"supporting_evidence_ids": [str(base.evidence_id), str(uuid4())]},
        {"supporting_evidence_ids": ["garbage"]},
    ]
    for prov in bad_provenance:
        with pytest.raises(EvidenceError) as caught:
            svc.add(_ctx(), MISSION, replace(ok, provenance=prov))
        assert caught.value.code == "evidence_support_missing"
    assert len(store.rows) == 3


def test_assumed_needs_assumption_text_but_not_source_or_locator() -> None:
    svc, _, _ = _service()
    row = svc.add(
        _ctx(),
        MISSION,
        EvidenceInput(EvidenceLabel.ASSUMED, None, None, provenance={"assumption_text": "a"}),
    )
    assert row.label == "assumed"
    for prov in ({}, {"assumption_text": ""}, {"assumption_text": "  "}, {"assumption_text": 3}):
        with pytest.raises(EvidenceError) as caught:
            svc.add(
                _ctx(), MISSION, EvidenceInput(EvidenceLabel.ASSUMED, None, None, provenance=prov)
            )
        assert caught.value.code == "evidence_assumption_missing"


def test_disputed_label_cannot_be_added_directly() -> None:
    svc, _, _ = _service()
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.DISPUTED, "s", "l"))
    assert caught.value.code == "evidence_label_not_allowed"


def test_confidence_outside_range_is_rejected() -> None:
    svc, _, _ = _service()
    with pytest.raises(EvidenceError) as caught:
        svc.add(
            _ctx(),
            MISSION,
            EvidenceInput(EvidenceLabel.REPORTED, "s", "l", confidence=Decimal("1.01")),
        )
    assert caught.value.code == "evidence_confidence_invalid"


def test_oversize_content_is_rejected_and_not_stored() -> None:
    svc, store, storage = _service(max_object_bytes=4)
    item = _observed(store, b"12345")
    with pytest.raises(EvidenceError) as caught:
        svc.add(_ctx(), MISSION, item)
    assert caught.value.code == "payload_too_large"
    assert store.rows == {}
    assert storage._objects == {}


def test_failed_insert_removes_the_stored_object() -> None:
    svc, store, storage = _service()
    item = _observed(store)
    store.fail_insert = True
    with pytest.raises(RuntimeError):
        svc.add(_ctx(), MISSION, item)
    assert storage._objects == {}


def test_dispute_inserts_new_row_and_leaves_original_unchanged() -> None:
    svc, store, _ = _service()
    original = svc.add(_ctx(), MISSION, _observed(store))
    snapshot = replace(original)
    disputed = svc.dispute(_ctx(), MISSION, original.evidence_id, "sensor drift")
    assert disputed.evidence_id != original.evidence_id
    assert disputed.label == "disputed"
    assert disputed.provenance["disputes_evidence_id"] == str(original.evidence_id)
    assert store.rows[original.evidence_id] == snapshot
    assert len(store.rows) == 2


def test_dispute_unknown_other_mission_or_blank_reason_is_rejected() -> None:
    svc, store, _ = _service()
    original = svc.add(_ctx(), MISSION, _observed(store))
    for mission, ev, reason, code in (
        (MISSION, uuid4(), "r", "evidence_not_found"),
        (uuid4(), original.evidence_id, "r", "evidence_not_found"),
        (MISSION, original.evidence_id, " ", "evidence_dispute_reason_required"),
    ):
        with pytest.raises(EvidenceError) as caught:
            svc.dispute(_ctx(), mission, ev, reason)
        assert caught.value.code == code
    assert len(store.rows) == 1


def test_staleness_is_computed_at_read_time_without_changing_the_row() -> None:
    svc, store, _ = _service()
    row = svc.add(
        _ctx(),
        MISSION,
        EvidenceInput(EvidenceLabel.REPORTED, "s", "l", fresh_until=NOW - timedelta(seconds=1)),
    )
    fresh = svc.add(
        _ctx(),
        MISSION,
        EvidenceInput(EvidenceLabel.REPORTED, "s", "l", fresh_until=NOW + timedelta(hours=1)),
    )
    forever = svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.REPORTED, "s", "l"))
    assert svc.get(_ctx(), MISSION, row.evidence_id).stale is True
    assert svc.get(_ctx(), MISSION, fresh.evidence_id).stale is False
    assert svc.get(_ctx(), MISSION, forever.evidence_id).stale is False
    assert [v.stale for v in svc.list_for_mission(_ctx(), MISSION)] == [True, False, False]
    assert store.rows[row.evidence_id] == row
    assert is_stale(NOW, NOW) is False


def test_read_content_detects_tampered_bytes() -> None:
    svc, store, storage = _service()
    row = svc.add(_ctx(), MISSION, _observed(store))
    assert row.content_ref is not None
    storage.put(_ctx(), row.content_ref, b"tampered", "text/plain")
    with pytest.raises(EvidenceError) as caught:
        svc.read_content(_ctx(), row)
    assert caught.value.code == "evidence_checksum_mismatch"


def test_read_content_missing_object_and_no_content() -> None:
    svc, store, _ = _service()
    row = svc.add(_ctx(), MISSION, _observed(store))
    ghost = replace(row, content_ref=f"evidence/{MISSION}/{uuid4()}")
    for bad in (ghost, replace(row, content_ref=None)):
        with pytest.raises(EvidenceError) as caught:
            svc.read_content(_ctx(), bad)
        assert caught.value.code == "evidence_content_missing"


def test_scope_mismatch_between_context_and_store_is_refused() -> None:
    svc, store, _ = _service()
    for ctx in (_ctx(tenant=uuid4()), _ctx(app="home")):
        with pytest.raises(EvidenceError) as caught:
            svc.add(ctx, MISSION, EvidenceInput(EvidenceLabel.REPORTED, "s", "l"))
        assert caught.value.code == "evidence_scope_mismatch"
        with pytest.raises(EvidenceError):
            svc.list_for_mission(ctx, MISSION)
    assert store.rows == {}


def test_other_tenant_cannot_read_stored_content() -> None:
    from platform_core.repositories.errors import NotFound

    svc, store, storage = _service()
    row = svc.add(_ctx(), MISSION, _observed(store))
    assert row.content_ref is not None
    with pytest.raises(NotFound):
        storage.get(_ctx(tenant=uuid4()), row.content_ref)


class _FakeSource:
    def __init__(self, items: list[EvidenceInput]) -> None:
        self.items = items
        self.queries: list[dict[str, Any]] = []

    def collect(self, query: Any) -> list[EvidenceInput]:
        self.queries.append(dict(query))
        return self.items


def test_evidence_source_items_pass_through_the_same_rules() -> None:
    svc, store, _ = _service()
    good = EvidenceInput(EvidenceLabel.REPORTED, "ticket", "T-1")
    source = _FakeSource([good])
    rows = svc.collect_from(_ctx(), MISSION, source, {"q": 1})
    assert [r.source for r in rows] == ["ticket"]
    assert source.queries == [{"q": 1}]
    bad = _FakeSource([EvidenceInput(EvidenceLabel.REPORTED, "", "")])
    with pytest.raises(EvidenceError):
        svc.collect_from(_ctx(), MISSION, bad, {})
    assert len(store.rows) == 1


# ---- Redaction of provenance and dispute reason (task 15.5, Z-014) -------------------------

_CANARY = "canary-secret-0123456789"


def _redacting_service() -> tuple[EvidenceService, FakeStore, InMemoryStorageAdapter]:
    from zogo_observability import Redactor

    redactor = Redactor(env={"ZOGO_TEST_CANARY_SECRET": _CANARY})
    return _service(redactor=redactor)


def test_add_redacts_provenance_but_not_content_or_checksum() -> None:
    svc, store, storage = _redacting_service()
    body = f"payload {_CANARY}".encode()
    item = EvidenceInput(
        EvidenceLabel.REPORTED,
        "ticket",
        "T-1",
        body,
        provenance={"note": f"saw {_CANARY}", "api_key": "x", "nested": {"l": [_CANARY]}},
    )
    row = svc.add(_ctx(), MISSION, item)
    assert _CANARY not in repr(store.rows[row.evidence_id].provenance)
    assert row.provenance["api_key"] == "[REDACTED]"
    assert row.checksum == checksum_payload(body)
    assert storage.get(_ctx(), row.content_ref or "") == body


def test_assumed_text_and_supporting_ids_survive_redaction() -> None:
    svc, store, _ = _redacting_service()
    first = svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.REPORTED, "s", "l", b"x"))
    inferred = svc.add(
        _ctx(),
        MISSION,
        EvidenceInput(
            EvidenceLabel.INFERRED,
            "a",
            "b",
            provenance={"supporting_evidence_ids": [str(first.evidence_id)]},
        ),
    )
    assert inferred.provenance["supporting_evidence_ids"] == [str(first.evidence_id)]


def test_dispute_reason_is_redacted() -> None:
    svc, store, _ = _redacting_service()
    original = svc.add(_ctx(), MISSION, EvidenceInput(EvidenceLabel.REPORTED, "s", "l", b"x"))
    disputed = svc.dispute(_ctx(), MISSION, original.evidence_id, f"leaked {_CANARY}")
    assert _CANARY not in repr(store.rows[disputed.evidence_id].provenance)
    assert disputed.provenance["reason"] == "leaked [REDACTED]"
