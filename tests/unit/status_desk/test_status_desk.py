from mission_core.domain.models import Sensitivity
from zogo_status_desk.agent import get_status_desk_agent
from zogo_status_desk.app import get_app
from zogo_status_desk.policies import status_desk_policy_rules
from zogo_status_desk.tools.components_list import status_desk_components_list_registration
from zogo_status_desk.tools.notice_publish import status_desk_notice_publish_registration
from zogo_status_desk.tools.notice_read_back import status_desk_notice_read_back_registration
from zogo_status_desk.verifiers import notice_digest_matches


def test_status_desk_tool_names_and_permissions() -> None:
    components = status_desk_components_list_registration()
    publish = status_desk_notice_publish_registration()
    read_back = status_desk_notice_read_back_registration()
    assert components.name == "status_desk_components_list"
    assert components.sensitivity == Sensitivity.READ
    assert components.idempotent_safe is True
    assert publish.name == "status_desk_notice_publish"
    assert publish.sensitivity == Sensitivity.WRITE
    assert publish.idempotent_safe is False
    assert publish.db_writing is True
    assert read_back.name == "status_desk_notice_read_back"


def test_status_desk_policy_requires_approval() -> None:
    rules = status_desk_policy_rules()
    assert len(rules) == 1
    assert rules[0].approval_mandatory is True
    assert rules[0].allow_self_approval is False


def test_status_desk_app_and_agent() -> None:
    definition = get_app()
    assert definition.manifest["app_id"] == "status_desk"
    agent = get_status_desk_agent("fake")
    assert agent.agent_id == "status_desk_investigator"
    assert "notice_digest_matches" in agent.verification_expectations


def test_status_desk_verifier_digest() -> None:
    body = "Status is operational"
    import hashlib

    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert notice_digest_matches(body, digest).result == "passed"
    assert notice_digest_matches("changed", digest).result == "failed"
