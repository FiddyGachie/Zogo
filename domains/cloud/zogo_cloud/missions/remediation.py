"""Cloud remediation mission types."""

from __future__ import annotations

REMEDIATION_ISSUE_TASKS = (
    ("prepare", ("cloud_remediation_prepare_issue",)),
    ("lookup", ("cloud_issue_find_by_marker",)),
    ("create", ("cloud_issue_create",)),
)

REMEDIATION_PATCH_TASKS = (
    ("prepare", ("cloud_remediation_prepare_patch",)),
    ("store", ("cloud_patch_propose",)),
)

VERIFY_TASKS = (
    ("ingest", ("cloud_ingest_repository",)),
    ("import_scans", ("cloud_scan_import_normalise",)),
    ("analyse", ("cloud_analyse_normalise",)),
    ("check_closure", ("cld.fresh_snapshot", "cld.fresh_scan", "cld.finding_absent")),
)
