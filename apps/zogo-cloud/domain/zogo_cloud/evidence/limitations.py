"""Fixed Cloud limitation catalog and pure derivation."""

from __future__ import annotations

LIMITATION_TEXT = {
    "runtime_telemetry_not_collected": "Runtime telemetry was not collected in the first scope.",
    "no_scan_imported": "No scan import was used in this assessment.",
    "scan_stale": "At least one used scan is stale at the assessment time.",
    "scan_time_unknown": "At least one used scan has an unknown generation time.",
    "scan_commit_mismatch": "A SARIF revision differs from the pinned assessment commit.",
    "scan_record_unmatched": "At least one dependency scan record matched no resolved package.",
    "exploit_status_unknown": "Known-exploitation status is unknown because no enrichment file was provided.",  # noqa: E501
    "manifest_unsupported": "An unsupported manifest or lockfile format was observed.",
    "manifest_unpinned": "A dependency declaration is unpinned.",
    "files_skipped": "One or more repository files were skipped.",
    "evidence_stale": "At least one evidence item cited by a risk item is stale.",
    "criticality_defaulted": "Repository criticality was defaulted to medium.",
    "token_permissions_assumed": "Workflow token privilege was assumed.",
    "credential_scope_unverified": "Repository credential scope could not be verified.",
    "visibility_unknown": "Repository visibility is unknown.",
    "explanation_unavailable": "The model explanation was unavailable or rejected.",
    "working_tree_dirty": (
        "The files read are the working copy and can differ from the commit named in the report."
    ),
}


def derive_limitations(persisted: dict[str, object]) -> list[dict[str, object]]:
    conditions = dict(persisted)
    limitations: list[dict[str, object]] = [
        {
            "code": "runtime_telemetry_not_collected",
            "text": LIMITATION_TEXT["runtime_telemetry_not_collected"],
            "affected_ids": [],
            "count": 1,
        }
    ]
    code_conditions = {
        "no_scan_imported": not bool(conditions.get("scan_import_ids")),
        "scan_stale": bool(conditions.get("scan_stale")),
        "scan_time_unknown": bool(conditions.get("scan_time_unknown")),
        "scan_commit_mismatch": bool(conditions.get("scan_commit_mismatch")),
        "scan_record_unmatched": bool(conditions.get("scan_record_unmatched")),
        "exploit_status_unknown": bool(conditions.get("exploit_status_unknown")),
        "manifest_unsupported": bool(conditions.get("manifest_unsupported")),
        "manifest_unpinned": bool(conditions.get("manifest_unpinned")),
        "files_skipped": bool(conditions.get("files_skipped")),
        "evidence_stale": bool(conditions.get("evidence_stale")),
        "criticality_defaulted": bool(conditions.get("criticality_defaulted")),
        "token_permissions_assumed": bool(conditions.get("token_permissions_assumed")),
        "credential_scope_unverified": bool(conditions.get("credential_scope_unverified")),
        "visibility_unknown": bool(conditions.get("visibility_unknown")),
        "explanation_unavailable": bool(conditions.get("explanation_unavailable")),
        # True and unknown (None) both apply; an explicit False or an absent key does not.
        "working_tree_dirty": conditions.get("working_tree_dirty", False) is not False,
    }
    for code in sorted(code_conditions):
        if code_conditions[code]:
            affected = (
                conditions.get("affected_ids", {}).get(code, [])
                if isinstance(conditions.get("affected_ids"), dict)
                else []
            )
            affected = list(affected)[:100]
            limitations.append(
                {
                    "code": code,
                    "text": LIMITATION_TEXT[code],
                    "affected_ids": affected,
                    "count": len(affected),
                }
            )
    return limitations
