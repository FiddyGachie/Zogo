"""Terminal hooks for Cloud remediation missions."""

from __future__ import annotations

from mission_core.services.terminal_hooks import (
    TerminalContext,
    VerificationSummary,
    hooks_for,
    register_terminal_hook,
)


def cloud_remediation_issue_hook(
    context: TerminalContext, verification: VerificationSummary
) -> None:
    # The concrete Finding and Remediation updates are owned by a tenant repository.
    # This hook deliberately performs no transition and is idempotent.
    return None


def register_cloud_terminal_hooks() -> None:
    for mission_type in (
        "cloud_remediation_issue",
        "cloud_remediation_patch",
        "cloud_remediation_verify",
    ):
        existing = hooks_for("cloud", mission_type)
        if not any(hook is cloud_remediation_issue_hook for hook in existing):
            register_terminal_hook("cloud", mission_type, cloud_remediation_issue_hook)
