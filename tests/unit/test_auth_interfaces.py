"""Unit tests for the auth interfaces (task 6.1; Requirements 3.1, 3.7, 4.7)."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from platform_core.auth import AuthAdapter, AuthFailure, Identity

_DOWN = frozenset({"down"})
_GOOD = frozenset({"good"})


class _FakeAdapter:
    async def authenticate(self, bearer_token: str) -> Identity:
        if bearer_token in _DOWN:
            raise AuthFailure("provider_unavailable")
        if bearer_token not in _GOOD:
            raise AuthFailure("unauthenticated")
        return Identity(subject="alice", issuer="zogo-local")


def test_identity_is_frozen_and_keyed_by_issuer_and_subject() -> None:
    identity = Identity(subject="alice", issuer="zogo-local")
    with pytest.raises(dataclasses.FrozenInstanceError):
        identity.subject = "bob"  # type: ignore[misc]
    assert identity.key == ("zogo-local", "alice")


def test_same_subject_different_issuer_has_different_key() -> None:
    local = Identity(subject="alice", issuer="zogo-local")
    oidc = Identity(subject="alice", issuer="https://idp.example")
    assert local.key != oidc.key
    assert local != oidc


@pytest.mark.parametrize("reason", ["unauthenticated", "provider_unavailable"])
def test_auth_failure_carries_only_its_reason(reason: str) -> None:
    failure = AuthFailure(reason)  # type: ignore[arg-type]
    assert failure.reason == reason
    assert str(failure) == reason
    assert failure.args == (reason,)


def test_auth_failure_rejects_unknown_reason() -> None:
    with pytest.raises(ValueError, match="invalid AuthFailure reason"):
        AuthFailure("secret-token")  # type: ignore[arg-type]


def test_adapter_protocol_is_satisfiable_and_failures_propagate() -> None:
    adapter: AuthAdapter = _FakeAdapter()
    assert asyncio.run(adapter.authenticate("good")).key == ("zogo-local", "alice")
    with pytest.raises(AuthFailure) as bad:
        asyncio.run(adapter.authenticate("bad"))
    assert bad.value.reason == "unauthenticated"
    with pytest.raises(AuthFailure) as down:
        asyncio.run(adapter.authenticate("down"))
    assert down.value.reason == "provider_unavailable"
