"""Mission remaining repository and event-store tests."""

from __future__ import annotations

from uuid import uuid4

from mission_core.repositories.mission_entities import (
    ActorIdentity,
    AgentRunRecorder,
    ApprovalRepository,
    PolicyRuleRepository,
)


class _Session:
    pass


def test_actor_identity_is_pair_not_subject_only() -> None:
    first = ActorIdentity("issuer-a", "alice")
    second = ActorIdentity("issuer-b", "alice")
    assert first != second


def test_policy_rule_repository_is_read_only_surface() -> None:
    repo = PolicyRuleRepository(_Session(), uuid4(), "cloud")  # type: ignore[arg-type]
    assert not hasattr(repo, "add")
    assert not hasattr(repo, "update")
    assert not hasattr(repo, "delete")


def test_remaining_repositories_bind_tenant_and_app() -> None:
    tenant_id = uuid4()
    approval = ApprovalRepository(_Session(), tenant_id, "cloud")  # type: ignore[arg-type]
    run = AgentRunRecorder(_Session(), tenant_id, "cloud")  # type: ignore[arg-type]
    assert approval.tenant_id == tenant_id
    assert approval.app_id == "cloud"
    assert run.tenant_id == tenant_id
