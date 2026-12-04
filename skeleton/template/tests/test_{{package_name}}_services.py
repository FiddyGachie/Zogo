# ruff: noqa: S101
"""Service-layer tests for {{app_title}} against the in-memory repository."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from {{package_name}}.models import {{AppTitle}}ItemCreate
from {{package_name}}.repositories import InMemory{{AppTitle}}Repository
from {{package_name}}.services import {{AppTitle}}DomainError, {{AppTitle}}Service


def test_list_is_empty_for_a_new_tenant(service: {{AppTitle}}Service, tenant_a: UUID) -> None:
    assert service.list_items(tenant_a) == []


def test_create_returns_a_server_owned_entity(
    service: {{AppTitle}}Service, tenant_a: UUID, fixed_now: datetime
) -> None:
    item = service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="first"))
    assert item.tenant_id == tenant_a
    assert item.name == "first"
    assert item.created_at == fixed_now
    assert service.list_items(tenant_a) == [item]
    assert service.get_item(tenant_a, item.id) == item


def test_input_is_trimmed() -> None:
    assert {{AppTitle}}ItemCreate(name="  padded  ").name == "padded"


@pytest.mark.parametrize("bad", ["", "   ", "x" * 201])
def test_invalid_names_are_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        {{AppTitle}}ItemCreate(name=bad)


def test_client_supplied_tenant_is_rejected(tenant_b: UUID) -> None:
    with pytest.raises(ValidationError):
        {{AppTitle}}ItemCreate.model_validate({"name": "x", "tenant_id": str(tenant_b)})


def test_duplicate_name_in_one_tenant_is_refused(
    service: {{AppTitle}}Service, tenant_a: UUID
) -> None:
    service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="same"))
    with pytest.raises({{AppTitle}}DomainError) as info:
        service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="same"))
    assert info.value.code == "item_name_exists"
    assert len(service.list_items(tenant_a)) == 1


def test_same_name_in_another_tenant_is_allowed(
    service: {{AppTitle}}Service, tenant_a: UUID, tenant_b: UUID
) -> None:
    service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="same"))
    other = service.create_item(tenant_b, {{AppTitle}}ItemCreate(name="same"))
    assert other.tenant_id == tenant_b


def test_tenant_isolation_on_list(
    service: {{AppTitle}}Service, tenant_a: UUID, tenant_b: UUID
) -> None:
    service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="a-only"))
    assert service.list_items(tenant_b) == []


def test_tenant_isolation_on_get(
    service: {{AppTitle}}Service, tenant_a: UUID, tenant_b: UUID
) -> None:
    item = service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="a-only"))
    with pytest.raises({{AppTitle}}DomainError) as info:
        service.get_item(tenant_b, item.id)
    assert info.value.code == "item_not_found"


def test_unknown_id_is_not_found(service: {{AppTitle}}Service, tenant_a: UUID) -> None:
    with pytest.raises({{AppTitle}}DomainError) as info:
        service.get_item(tenant_a, uuid4())
    assert info.value.code == "item_not_found"


def test_listing_is_ordered_by_creation_time(tenant_a: UUID, fixed_now: datetime) -> None:
    times = iter([fixed_now.replace(minute=2), fixed_now.replace(minute=1)])
    service = {{AppTitle}}Service(InMemory{{AppTitle}}Repository(clock=lambda: next(times)))
    later = service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="created-first"))
    earlier = service.create_item(tenant_a, {{AppTitle}}ItemCreate(name="created-second"))
    assert service.list_items(tenant_a) == [earlier, later]
