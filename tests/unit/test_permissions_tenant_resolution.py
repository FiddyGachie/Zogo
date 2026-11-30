"""Unit tests for permissions and tenant resolution (task 8.1).

Requirements 3.5, 5.2, 5.4 to 5.7, 5.10, 5.11.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from platform_core.auth import Identity
from platform_core.permissions import (
    MATRIX_VERSION,
    PERMISSION_MATRIX,
    Permission,
    Role,
    is_allowed,
)
from platform_core.tenant_resolution import (
    Membership,
    NoMembership,
    TenantNotPermitted,
    TenantSelectionRequired,
    load_memberships,
    resolve_tenant,
)

_P = Permission
_ALL = frozenset(Permission)
_EXPECTED: dict[Role, frozenset[Permission]] = {
    Role.OWNER: _ALL,
    Role.ADMIN: _ALL,
    Role.MEMBER: frozenset({_P.TENANT_READ, _P.APP_READ, _P.STORAGE_READ, _P.STORAGE_WRITE}),
    Role.VIEWER: frozenset({_P.TENANT_READ, _P.APP_READ, _P.STORAGE_READ}),
}


def test_role_values() -> None:
    assert {r.value for r in Role} == {"owner", "admin", "member", "viewer"}


def test_matrix_version_is_positive_int() -> None:
    assert isinstance(MATRIX_VERSION, int) and MATRIX_VERSION >= 1


def test_matrix_covers_every_role_exactly() -> None:
    assert set(PERMISSION_MATRIX) == set(Role)


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("permission", list(Permission))
def test_every_role_permission_pair(role: Role, permission: Permission) -> None:
    expected = permission in _EXPECTED[role]
    assert is_allowed(role, permission) is expected
    assert (permission in PERMISSION_MATRIX[role]) is expected


def test_matrix_is_read_only() -> None:
    with pytest.raises(TypeError):
        PERMISSION_MATRIX[Role.VIEWER] = _ALL  # type: ignore[index]


def _m(role: Role = Role.MEMBER) -> Membership:
    return Membership(tenant_id=uuid4(), tenant_name="t", role=role)


def test_no_membership() -> None:
    with pytest.raises(NoMembership) as exc:
        resolve_tenant([], None)
    assert exc.value.code == "no_membership"
    with pytest.raises(NoMembership):
        resolve_tenant([], str(uuid4()))


def test_single_membership_without_selector() -> None:
    m = _m()
    assert resolve_tenant([m], None) is m


def test_multiple_memberships_without_selector() -> None:
    with pytest.raises(TenantSelectionRequired) as exc:
        resolve_tenant([_m(), _m()], None)
    assert exc.value.code == "tenant_selection_required"


def test_selector_matches_held_membership() -> None:
    a, b = _m(Role.OWNER), _m(Role.VIEWER)
    assert resolve_tenant([a, b], str(b.tenant_id)) is b
    assert resolve_tenant([a, b], b.tenant_id) is b
    assert resolve_tenant([a], str(a.tenant_id).upper()) is a


def test_selector_not_held_is_not_permitted() -> None:
    with pytest.raises(TenantNotPermitted) as exc:
        resolve_tenant([_m()], str(uuid4()))
    assert exc.value.code == "tenant_not_permitted"


@pytest.mark.parametrize("selector", ["", "  ", "not-a-uuid", "0" * 5])
def test_present_but_invalid_selector_fails_closed(selector: str) -> None:
    with pytest.raises(TenantNotPermitted):
        resolve_tenant([_m()], selector)


def test_lookup_receives_only_identity_key() -> None:
    calls: list[tuple[str, str]] = []
    held = [_m()]

    def lookup(issuer: str, subject: str) -> Sequence[Membership]:
        calls.append((issuer, subject))
        return held

    got = load_memberships(lookup, Identity(subject="alice", issuer="zogo-local"))
    assert got is held
    assert calls == [("zogo-local", "alice")]


def test_selected_membership_carries_tenant_and_role() -> None:
    tid = UUID(int=7)
    m = Membership(tenant_id=tid, tenant_name="alpha", role=Role.ADMIN)
    got = resolve_tenant([m, _m()], str(tid))
    assert (got.tenant_id, got.tenant_name, got.role) == (tid, "alpha", Role.ADMIN)
