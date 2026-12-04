"""Live checks of Requirement 29.4 for GitHub and GitLab. Opt-in: marker ``live_provider``."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.integration.cloud_live.harness import (
    ALLOWED_METHODS,
    MAX_REQUESTS,
    REQUIRED_CHECKS,
    EvidenceRefusedError,
    ProviderName,
    evidence_file_name,
    write_evidence_atomic,
)
from tests.integration.cloud_live.live_checks import (
    LiveRun,
    LiveSession,
    build_evidence,
    current_zogo_commit,
)

pytestmark = [pytest.mark.live_provider, pytest.mark.timeout(900, method="thread")]

OPTIONAL_CHECKS = (
    "list_tree_second_page",
    "find_issues_by_marker",
    "get_rate_limit",
    "rate_limit_headers",
)


@pytest.fixture(params=["github", "gitlab"])
def provider_id(request: pytest.FixtureRequest) -> ProviderName:
    value: ProviderName = request.param
    return value


@pytest.fixture
def live_run(provider_id: ProviderName, live_session: LiveSession) -> LiveRun:
    return live_session.get(provider_id)


@pytest.mark.parametrize("check", REQUIRED_CHECKS)
def test_required_check_passed(live_run: LiveRun, check: str) -> None:
    result = live_run.checks[check]
    assert result.status == "passed", f"{check}: {result.status} ({result.reason})"


@pytest.mark.parametrize("check", OPTIONAL_CHECKS)
def test_other_check_did_not_fail(live_run: LiveRun, check: str) -> None:
    result = live_run.checks[check]
    assert result.status != "failed", f"{check}: {result.reason}"


def test_only_get_and_head_within_cap(live_run: LiveRun) -> None:
    assert live_run.counter.methods_seen <= ALLOWED_METHODS
    assert live_run.counter.count <= MAX_REQUESTS
    assert not live_run.counter.violations


def test_no_write_scope_detected(live_run: LiveRun) -> None:
    assert "write_scope" not in live_run.credential_result


def test_write_live_evidence_file(
    live_run: LiveRun, write_live_evidence: bool, repo_root: Path
) -> None:
    if not write_live_evidence:
        pytest.skip("--write-live-evidence was not given; no evidence file is written")
    assert live_run.executed
    config = live_run.config
    try:
        document = build_evidence(live_run, repo_root, current_zogo_commit(repo_root))
        write_evidence_atomic(
            repo_root / "docs" / "evidence",
            evidence_file_name(config.provider_id, config.instance_label),
            document,
            os.environ[config.credential_ref],
            executed=live_run.executed,
        )
    except (ValueError, EvidenceRefusedError) as error:
        pytest.fail(f"evidence not written: {error}", pytrace=False)
    assert document["result"] == "passed", "evidence was written with a result other than passed"
