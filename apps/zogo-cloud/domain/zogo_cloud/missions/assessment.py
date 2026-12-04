"""Cloud assessment mission type and deterministic planner."""

from __future__ import annotations

ASSESSMENT_TASKS = (
    ("ingest", ("cloud_ingest_repository",)),
    ("import_scans", ("cloud_scan_import_normalise",)),
    ("analyse", ("cloud_analyse_normalise",)),
    ("score_and_forecast", ("cloud_graph_build", "cloud_risk_score", "cloud_forecast_build")),
    ("investigate", ("cloud_security_investigator",)),
)

ASSESSMENT_REQUIRED_RULES = (
    "cld.evidence_complete",
    "cld.edges_cited",
    "cld.score_recomputation",
    "cld.no_secret_values",
    "cld.claims_policy",
    "cld.commit_pinned",
)


def plan_assessment() -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    dependencies: tuple[str, ...] = ()
    for name, tools in ASSESSMENT_TASKS:
        result.append({"name": name, "dependencies": list(dependencies), "tools": list(tools)})
        dependencies = dependencies + (name,)
    return result
