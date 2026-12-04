"""ZOGO Cloud security evidence and assessment tables.

Revision ID: cloud_security_0001
Revises: mission_engine_0002
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "cloud_security_0001"
down_revision: str | None = "mission_engine_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_SCHEMA = "app_cloud"
APP_ROLE = "zogo_app_cloud"
HOME_ROLE = "zogo_app_home"


def _common_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False, server_default="cloud"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("correlation_id", sa.Text(), nullable=False, server_default="unbound"),
        sa.CheckConstraint("app_id = 'cloud'", name="cloud_app_id"),
    ]


def upgrade() -> None:
    op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS app_cloud"))
    op.execute(sa.text("GRANT USAGE ON SCHEMA app_cloud TO zogo_app_cloud"))
    op.execute(sa.text("REVOKE ALL ON SCHEMA app_cloud FROM zogo_app_home"))

    op.create_table(
        "cloud_repository",
        *_common_columns(),
        sa.Column("repository_id", sa.UUID(), primary_key=True),
        sa.Column("provider_id", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("credential_ref", sa.Text(), nullable=False),
        sa.Column("default_branch", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("criticality", sa.Text(), nullable=False, server_default="medium"),
        sa.Column("criticality_set", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("credential_check", sa.JSON(), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "provider_id in ('github','local_fixture')",
            name="cloud_repository_provider",
        ),
        sa.CheckConstraint(
            "visibility in ('public','private','unknown')",
            name="cloud_repository_visibility",
        ),
        sa.CheckConstraint(
            "criticality in ('low','medium','high','critical')",
            name="cloud_repository_criticality",
        ),
        sa.UniqueConstraint("tenant_id", "app_id", "provider_id", "full_name"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_snapshot",
        *_common_columns(),
        sa.Column("snapshot_id", sa.UUID(), primary_key=True),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scan_import_ids", sa.ARRAY(sa.UUID()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "commit_sha ~ '^[0-9a-f]{40}$'",
            name="cloud_snapshot_commit_sha",
        ),
        sa.UniqueConstraint("tenant_id", "app_id", "mission_id"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_evidence",
        *_common_columns(),
        sa.Column("evidence_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("locator", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confidence", sa.Numeric(3, 2), nullable=False),
        sa.Column("content_ref", sa.Text(), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "label in ('observed','reported','inferred','assumed','disputed')",
            name="cloud_evidence_label",
        ),
        sa.CheckConstraint(
            "checksum ~ '^[0-9a-f]{64}$'",
            name="cloud_evidence_checksum",
        ),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_scan_import",
        *_common_columns(),
        sa.Column("import_id", sa.UUID(), primary_key=True),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("tool_version", sa.Text(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True)),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("uploader_issuer", sa.Text(), nullable=False),
        sa.Column("uploader_subject", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "format in ('sarif','pip_audit','npm_audit','known_exploited')",
            name="cloud_scan_format",
        ),
        sa.CheckConstraint(
            "checksum ~ '^[0-9a-f]{64}$'",
            name="cloud_scan_checksum",
        ),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_finding",
        *_common_columns(),
        sa.Column("finding_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("finding_type", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("catalog_version", sa.Text(), nullable=False),
        sa.Column("stable_key", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("locator_key", sa.Text(), nullable=False),
        sa.Column(
            "evidence_ids",
            sa.ARRAY(sa.UUID()),
            nullable=False,
        ),
        sa.Column("asset_ids", sa.ARRAY(sa.UUID()), nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("provider_reference", sa.JSON()),
        sa.Column("verification_mission_id", sa.UUID()),
        sa.CheckConstraint(
            "finding_type in ("
            "'vulnerable_dependency','exposed_secret','risky_workflow','code_weakness')",
            name="cloud_finding_type",
        ),
        sa.CheckConstraint(
            "status in ('open','issue_opened','patch_proposed','resolved_verified')",
            name="cloud_finding_status",
        ),
        sa.CheckConstraint(
            "cardinality(evidence_ids) >= 1",
            name="cloud_finding_evidence",
        ),
        sa.UniqueConstraint("snapshot_id", "stable_key", name="cloud_finding_idempotent"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_risk_item",
        *_common_columns(),
        sa.Column("risk_item_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("e", sa.Numeric(5, 4), nullable=False),
        sa.Column("x", sa.Numeric(5, 4), nullable=False),
        sa.Column("p", sa.Numeric(5, 4), nullable=False),
        sa.Column("c", sa.Numeric(5, 4), nullable=False),
        sa.Column("k", sa.Numeric(5, 4), nullable=False),
        sa.Column("f", sa.Numeric(5, 4), nullable=False),
        sa.Column("b", sa.Numeric(12, 9), nullable=False),
        sa.Column("q", sa.Numeric(12, 9), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("risk_band", sa.Text(), nullable=False),
        sa.Column("scoring_version", sa.Text(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("stable_key", sa.Text(), nullable=False),
        sa.Column(
            "evidence_ids",
            sa.ARRAY(sa.UUID()),
            nullable=False,
        ),
        sa.Column("factor_sources", sa.JSON(), nullable=False),
        sa.CheckConstraint("score between 0 and 100", name="cloud_risk_score"),
        sa.CheckConstraint(
            "cardinality(evidence_ids) >= 1",
            name="cloud_risk_evidence",
        ),
        sa.UniqueConstraint("snapshot_id", "rank", name="cloud_risk_rank"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_graph_edge",
        *_common_columns(),
        sa.Column("edge_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("from_node_id", sa.UUID(), nullable=False),
        sa.Column("to_node_id", sa.UUID(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False),
        sa.Column("edge_type", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column(
            "evidence_ids",
            sa.ARRAY(sa.UUID()),
            nullable=False,
        ),
        sa.Column("assumption_ids", sa.ARRAY(sa.UUID()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "edge_type in ('observed','inferred')",
            name="cloud_edge_type",
        ),
        sa.CheckConstraint(
            "rule_id in ('AP-01','AP-02','AP-03','AP-04','AP-05','AP-06')",
            name="cloud_edge_rule",
        ),
        sa.CheckConstraint(
            "cardinality(evidence_ids) >= 1",
            name="cloud_edge_evidence",
        ),
        sa.CheckConstraint(
            "(edge_type = 'inferred') = (cardinality(assumption_ids) >= 1)",
            name="cloud_edge_assumptions",
        ),
        sa.UniqueConstraint("snapshot_id", "rule_id", "from_node_id", "to_node_id"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_remediation",
        *_common_columns(),
        sa.Column("remediation_id", sa.UUID(), primary_key=True),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("remediation_type", sa.Text(), nullable=False),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="requested"),
        sa.Column("provider_reference", sa.JSON()),
        sa.Column("requested_by_issuer", sa.Text(), nullable=False),
        sa.Column("requested_by_subject", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "remediation_type in ('issue','patch')",
            name="cloud_remediation_type",
        ),
        sa.CheckConstraint(
            "status in ('requested','applied','failed','cancelled')",
            name="cloud_remediation_status",
        ),
        sa.UniqueConstraint("tenant_id", "app_id", "mission_id"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_limitation",
        *_common_columns(),
        sa.Column("limitation_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("affected_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count >= 1", name="cloud_limitation_count"),
        sa.UniqueConstraint("snapshot_id", "code"),
        schema=APP_SCHEMA,
    )

    op.create_table(
        "cloud_asset",
        *_common_columns(),
        sa.Column("asset_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("asset_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("locator", sa.Text(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.CheckConstraint(
            "asset_type in ('repository','package','workflow','config_file')",
            name="cloud_asset_type",
        ),
        sa.CheckConstraint("cardinality(evidence_ids) >= 1", name="cloud_asset_evidence"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_identity",
        *_common_columns(),
        sa.Column("identity_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("identity_type", sa.Text(), nullable=False),
        sa.Column("privilege_level", sa.Text(), nullable=False),
        sa.Column("privilege_basis", sa.Text(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.CheckConstraint(
            "identity_type in ('ci_token','secret_reference','leaked_credential')",
            name="cloud_identity_type",
        ),
        sa.CheckConstraint(
            "privilege_level in ('none','read','write','admin')",
            name="cloud_identity_privilege",
        ),
        sa.CheckConstraint(
            "privilege_basis in ('declared','assumed')",
            name="cloud_identity_basis",
        ),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_exposure",
        *_common_columns(),
        sa.Column("exposure_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("exposure_type", sa.Text(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.CheckConstraint(
            "exposure_type in ("
            "'public_repository','private_repository','visibility_unknown','external_trigger')",
            name="cloud_exposure_type",
        ),
        sa.CheckConstraint("cardinality(evidence_ids) >= 1", name="cloud_exposure_evidence"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_observation",
        *_common_columns(),
        sa.Column("observation_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("observation_type", sa.Text(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "observation_type in ("
            "'file_skipped','config_parse_failed','manifest_entry_unresolved',"
            "'manifest_unsupported','lockfile_version_unsupported','scan_record_unmatched',"
            "'version_comparison_failed','workflow_trigger','secret_allowlisted',"
            "'paths_truncated','repository_summary')",
            name="cloud_observation_type",
        ),
        sa.CheckConstraint(
            "octet_length(detail::text) <= 2048", name="cloud_observation_detail_size"
        ),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_vulnerability",
        *_common_columns(),
        sa.Column("vulnerability_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("ecosystem", sa.Text()),
        sa.Column("package_name", sa.Text()),
        sa.Column("package_version", sa.Text()),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("score", sa.Numeric(3, 1)),
        sa.Column("fixed_versions", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("known_exploited", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("scan_import_id", sa.UUID()),
        sa.CheckConstraint("kind in ('dependency','code')", name="cloud_vulnerability_kind"),
        sa.CheckConstraint(
            "score is null or score between 0 and 10", name="cloud_vulnerability_score"
        ),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_graph_node",
        *_common_columns(),
        sa.Column("node_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("node_type", sa.Text(), nullable=False),
        sa.Column("ref_id", sa.UUID()),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.CheckConstraint(
            "node_type in ("
            "'exposure','workflow','identity','repository','external_system','package','config_file')",
            name="cloud_graph_node_type",
        ),
        sa.CheckConstraint("cardinality(evidence_ids) >= 1", name="cloud_graph_node_evidence"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_attack_path",
        *_common_columns(),
        sa.Column("path_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("path_type", sa.Text(), nullable=False),
        sa.Column("length", sa.Integer(), nullable=False),
        sa.Column("edge_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.Column("risk_item_id", sa.UUID()),
        sa.CheckConstraint("path_type in ('observed','inferred')", name="cloud_attack_path_type"),
        sa.CheckConstraint("length between 1 and 10", name="cloud_attack_path_length"),
        sa.CheckConstraint("cardinality(edge_ids) = length", name="cloud_attack_path_edges"),
        schema=APP_SCHEMA,
    )
    op.create_table(
        "cloud_forecast_scenario",
        *_common_columns(),
        sa.Column("scenario_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("path_id", sa.UUID(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("time_horizon_days", sa.Integer(), nullable=False),
        sa.Column("likelihood_band", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("confidence_label", sa.Text(), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.UUID()), nullable=False),
        sa.Column("assumptions", sa.JSON(), nullable=False),
        sa.Column("recommended_controls", sa.JSON(), nullable=False),
        sa.Column("probabilistic_label", sa.Text(), nullable=False),
        sa.CheckConstraint("time_horizon_days in (7,30,90)", name="cloud_forecast_horizon"),
        sa.CheckConstraint(
            "likelihood_band in ('low','moderate','elevated')",
            name="cloud_forecast_likelihood",
        ),
        sa.CheckConstraint("cardinality(evidence_ids) >= 1", name="cloud_forecast_evidence"),
        schema=APP_SCHEMA,
    )

    extra_columns = {
        "cloud_snapshot": (
            sa.Column(
                "catalog_version", sa.Text(), nullable=False, server_default="cloud-rules-v1"
            ),
            sa.Column("scoring_version", sa.Text(), nullable=False, server_default="cloud-risk-v1"),
            sa.Column("investigation", sa.JSON()),
        ),
        "cloud_asset": (
            sa.Column("ecosystem", sa.Text()),
            sa.Column("version", sa.Text()),
            sa.Column("scope", sa.Text()),
            sa.Column("resolved", sa.Boolean()),
        ),
        "cloud_identity": (
            sa.Column("label", sa.Text()),
            sa.Column("asset_id", sa.UUID()),
        ),
        "cloud_exposure": (sa.Column("asset_id", sa.UUID()),),
        "cloud_observation": (sa.Column("observed_at", sa.DateTime(timezone=True)),),
        "cloud_vulnerability": (sa.Column("evidence_id", sa.UUID(), nullable=False),),
        "cloud_finding": (sa.Column("repository_id", sa.UUID(), nullable=False),),
        "cloud_risk_item": (
            sa.Column("path_id", sa.UUID()),
            sa.Column("finding_id", sa.UUID()),
            sa.Column("weights", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("template_explanation", sa.Text(), nullable=False, server_default=""),
            sa.Column("model_explanation", sa.Text()),
            sa.Column("model_explanation_evidence_ids", sa.ARRAY(sa.UUID())),
        ),
        "cloud_forecast_scenario": (
            sa.Column("limitations", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        ),
    }
    for table, columns in extra_columns.items():
        for column in columns:
            op.add_column(table, column, schema=APP_SCHEMA)

    entity_ids = {
        "cloud_repository": "repository_id",
        "cloud_snapshot": "snapshot_id",
        "cloud_evidence": "evidence_id",
        "cloud_scan_import": "import_id",
        "cloud_finding": "finding_id",
        "cloud_risk_item": "risk_item_id",
        "cloud_graph_node": "node_id",
        "cloud_graph_edge": "edge_id",
        "cloud_remediation": "remediation_id",
        "cloud_limitation": "limitation_id",
        "cloud_asset": "asset_id",
        "cloud_identity": "identity_id",
        "cloud_exposure": "exposure_id",
        "cloud_observation": "observation_id",
        "cloud_vulnerability": "vulnerability_id",
        "cloud_attack_path": "path_id",
        "cloud_forecast_scenario": "scenario_id",
    }
    for table, identifier in entity_ids.items():
        op.create_unique_constraint(
            f"{table}_tenant_app_id_key",
            table,
            ["tenant_id", "app_id", identifier],
            schema=APP_SCHEMA,
        )

    # Composite scope keys make cross-tenant and cross-snapshot references impossible.
    op.create_unique_constraint(
        "mission_tenant_app_id_key",
        "mission",
        ["tenant_id", "app_id", "mission_id"],
        schema="platform",
    )
    op.create_unique_constraint(
        "cloud_graph_node_snapshot_id_key",
        "cloud_graph_node",
        ["tenant_id", "app_id", "snapshot_id", "node_id"],
        schema=APP_SCHEMA,
    )
    for table, identifier, constraint in (
        ("cloud_asset", "asset_id", "asset_snapshot_id_key"),
        ("cloud_finding", "finding_id", "finding_snapshot_id_key"),
        ("cloud_attack_path", "path_id", "attack_path_snapshot_id_key"),
        ("cloud_risk_item", "risk_item_id", "risk_snapshot_id_key"),
    ):
        op.create_unique_constraint(
            f"cloud_{constraint}",
            table,
            ["tenant_id", "app_id", "snapshot_id", identifier],
            schema=APP_SCHEMA,
        )
    foreign_keys = (
        (
            "cloud_snapshot",
            ["tenant_id", "app_id", "repository_id"],
            "cloud_repository",
            ["tenant_id", "app_id", "repository_id"],
            "snapshot_repository_scope",
        ),
        (
            "cloud_snapshot",
            ["tenant_id", "app_id", "mission_id"],
            "platform.mission",
            ["tenant_id", "app_id", "mission_id"],
            "snapshot_mission_scope",
        ),
        (
            "cloud_evidence",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "evidence_snapshot_scope",
        ),
        (
            "cloud_scan_import",
            ["tenant_id", "app_id", "repository_id"],
            "cloud_repository",
            ["tenant_id", "app_id", "repository_id"],
            "scan_repository_scope",
        ),
        (
            "cloud_finding",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "finding_snapshot_scope",
        ),
        (
            "cloud_finding",
            ["tenant_id", "app_id", "repository_id"],
            "cloud_repository",
            ["tenant_id", "app_id", "repository_id"],
            "finding_repository_scope",
        ),
        (
            "cloud_risk_item",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "risk_snapshot_scope",
        ),
        (
            "cloud_graph_node",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "graph_node_snapshot_scope",
        ),
        (
            "cloud_graph_edge",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "graph_edge_snapshot_scope",
        ),
        (
            "cloud_graph_edge",
            ["tenant_id", "app_id", "snapshot_id", "from_node_id"],
            "cloud_graph_node",
            ["tenant_id", "app_id", "snapshot_id", "node_id"],
            "graph_edge_from_node_scope",
        ),
        (
            "cloud_graph_edge",
            ["tenant_id", "app_id", "snapshot_id", "to_node_id"],
            "cloud_graph_node",
            ["tenant_id", "app_id", "snapshot_id", "node_id"],
            "graph_edge_to_node_scope",
        ),
        (
            "cloud_attack_path",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "attack_path_snapshot_scope",
        ),
        (
            "cloud_risk_item",
            ["tenant_id", "app_id", "snapshot_id", "path_id"],
            "cloud_attack_path",
            ["tenant_id", "app_id", "snapshot_id", "path_id"],
            "risk_path_scope",
        ),
        (
            "cloud_risk_item",
            ["tenant_id", "app_id", "snapshot_id", "finding_id"],
            "cloud_finding",
            ["tenant_id", "app_id", "snapshot_id", "finding_id"],
            "risk_finding_scope",
        ),
        (
            "cloud_attack_path",
            ["tenant_id", "app_id", "snapshot_id", "risk_item_id"],
            "cloud_risk_item",
            ["tenant_id", "app_id", "snapshot_id", "risk_item_id"],
            "attack_path_risk_scope",
        ),
        (
            "cloud_forecast_scenario",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "forecast_snapshot_scope",
        ),
        (
            "cloud_forecast_scenario",
            ["tenant_id", "app_id", "snapshot_id", "path_id"],
            "cloud_attack_path",
            ["tenant_id", "app_id", "snapshot_id", "path_id"],
            "forecast_path_scope",
        ),
        (
            "cloud_remediation",
            ["tenant_id", "app_id", "finding_id"],
            "cloud_finding",
            ["tenant_id", "app_id", "finding_id"],
            "remediation_finding_scope",
        ),
        (
            "cloud_remediation",
            ["tenant_id", "app_id", "repository_id"],
            "cloud_repository",
            ["tenant_id", "app_id", "repository_id"],
            "remediation_repository_scope",
        ),
        (
            "cloud_remediation",
            ["tenant_id", "app_id", "mission_id"],
            "platform.mission",
            ["tenant_id", "app_id", "mission_id"],
            "remediation_mission_scope",
        ),
        (
            "cloud_limitation",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "limitation_snapshot_scope",
        ),
        (
            "cloud_asset",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "asset_snapshot_scope",
        ),
        (
            "cloud_identity",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "identity_snapshot_scope",
        ),
        (
            "cloud_identity",
            ["tenant_id", "app_id", "snapshot_id", "asset_id"],
            "cloud_asset",
            ["tenant_id", "app_id", "snapshot_id", "asset_id"],
            "identity_asset_scope",
        ),
        (
            "cloud_exposure",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "exposure_snapshot_scope",
        ),
        (
            "cloud_exposure",
            ["tenant_id", "app_id", "snapshot_id", "asset_id"],
            "cloud_asset",
            ["tenant_id", "app_id", "snapshot_id", "asset_id"],
            "exposure_asset_scope",
        ),
        (
            "cloud_observation",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "observation_snapshot_scope",
        ),
        (
            "cloud_vulnerability",
            ["tenant_id", "app_id", "snapshot_id"],
            "cloud_snapshot",
            ["tenant_id", "app_id", "snapshot_id"],
            "vulnerability_snapshot_scope",
        ),
        (
            "cloud_vulnerability",
            ["tenant_id", "app_id", "scan_import_id"],
            "cloud_scan_import",
            ["tenant_id", "app_id", "import_id"],
            "vulnerability_scan_scope",
        ),
        (
            "cloud_vulnerability",
            ["tenant_id", "app_id", "evidence_id"],
            "cloud_evidence",
            ["tenant_id", "app_id", "evidence_id"],
            "vulnerability_evidence_scope",
        ),
    )
    for table, local_columns, target, target_columns, constraint in foreign_keys:
        target_schema, target_table = (
            target.split(".", 1) if "." in target else (APP_SCHEMA, target)
        )
        op.create_foreign_key(
            constraint,
            table,
            target_table,
            local_columns,
            target_columns,
            source_schema=APP_SCHEMA,
            referent_schema=target_schema,
        )

    checks = (
        (
            "cloud_repository",
            "full_name ~ '^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$'",
            "repository_full_name",
        ),
        (
            "cloud_repository",
            "credential_ref ~ '^[A-Z][A-Z0-9_]{2,63}$'",
            "repository_credential_ref",
        ),
        ("cloud_scan_import", "result_count >= 0", "scan_result_count"),
        ("cloud_finding", "stable_key ~ '^[0-9a-f]{64}$'", "finding_stable_key"),
        (
            "cloud_finding",
            "severity in ('critical','high','medium','low','none','unknown')",
            "finding_severity",
        ),
        ("cloud_finding", "length(title) <= 200", "finding_title_length"),
        ("cloud_risk_item", "kind in ('path','finding')", "risk_kind"),
        ("cloud_risk_item", "(kind = 'path') = (path_id IS NOT NULL)", "risk_path_kind"),
        ("cloud_risk_item", "(kind = 'finding') = (finding_id IS NOT NULL)", "risk_finding_kind"),
        (
            "cloud_risk_item",
            "e between 0 and 1 and x between 0 and 1 and p between 0 and 1 "
            "and c between 0 and 1 and k between 0 and 1 and f between 0 and 1",
            "risk_factors",
        ),
        (
            "cloud_risk_item",
            "risk_band in ('critical','high','medium','low','informational')",
            "risk_band",
        ),
        ("cloud_risk_item", "rank >= 1", "risk_rank"),
        (
            "cloud_vulnerability",
            "severity in ('critical','high','medium','low','none','unknown')",
            "vulnerability_severity",
        ),
        ("cloud_vulnerability", "score is null or score between 0 and 10", "vulnerability_score"),
        ("cloud_limitation", "cardinality(affected_ids) <= 100", "limitation_affected_ids"),
        (
            "cloud_limitation",
            "code in ('runtime_telemetry_not_collected','no_scan_imported','scan_stale',"
            "'scan_time_unknown','scan_commit_mismatch','scan_record_unmatched',"
            "'exploit_status_unknown','manifest_unsupported','manifest_unpinned','files_skipped',"
            "'evidence_stale','criticality_defaulted','token_permissions_assumed',"
            "'credential_scope_unverified','visibility_unknown','explanation_unavailable')",
            "limitation_code",
        ),
        ("cloud_forecast_scenario", "confidence between 0 and 1", "forecast_confidence"),
        (
            "cloud_forecast_scenario",
            "confidence_label in ('low','medium','high')",
            "forecast_confidence_label",
        ),
        (
            "cloud_forecast_scenario",
            "jsonb_array_length(assumptions::jsonb) >= 1",
            "forecast_assumptions",
        ),
        ("cloud_forecast_scenario", "rank >= 1", "forecast_rank"),
    )
    for table, expression, constraint in checks:
        op.create_check_constraint(constraint, table, expression, schema=APP_SCHEMA)
    op.create_unique_constraint(
        "cloud_asset_snapshot_identity_key",
        "cloud_asset",
        ["snapshot_id", "asset_type", "locator", "name", "version"],
        schema=APP_SCHEMA,
    )
    op.create_unique_constraint(
        "cloud_vulnerability_import_record_key",
        "cloud_vulnerability",
        [
            "tenant_id",
            "app_id",
            "snapshot_id",
            "scan_import_id",
            "source_id",
            "package_name",
            "package_version",
        ],
        schema=APP_SCHEMA,
    )
    op.create_unique_constraint(
        "cloud_forecast_scenario_snapshot_rank_key",
        "cloud_forecast_scenario",
        ["snapshot_id", "rank"],
        schema=APP_SCHEMA,
    )

    indexes = (
        ("cloud_finding_snapshot_status", "cloud_finding", ["snapshot_id", "status"], False, None),
        (
            "cloud_finding_repository_stable",
            "cloud_finding",
            ["repository_id", "stable_key"],
            False,
            None,
        ),
        ("cloud_risk_item_snapshot_rank", "cloud_risk_item", ["snapshot_id", "rank"], False, None),
        ("cloud_graph_edge_snapshot", "cloud_graph_edge", ["snapshot_id"], False, None),
        ("cloud_graph_edge_from_node", "cloud_graph_edge", ["from_node_id"], False, None),
        (
            "cloud_scan_import_repository_created",
            "cloud_scan_import",
            ["repository_id", "created_at"],
            False,
            None,
        ),
        (
            "cloud_snapshot_repository_as_of",
            "cloud_snapshot",
            ["repository_id", "as_of"],
            False,
            None,
        ),
        ("cloud_remediation_finding", "cloud_remediation", ["finding_id"], False, None),
        (
            "cloud_repository_summary_once",
            "cloud_observation",
            ["snapshot_id"],
            True,
            sa.text("observation_type = 'repository_summary'"),
        ),
        (
            "cloud_remediation_open_once",
            "cloud_remediation",
            ["finding_id", "remediation_type"],
            True,
            sa.text("status = 'requested'"),
        ),
    )
    for name, table, columns, unique, predicate in indexes:
        op.create_index(
            name,
            table,
            columns,
            unique=unique,
            schema=APP_SCHEMA,
            postgresql_where=predicate,
        )

    tables = (
        "cloud_repository",
        "cloud_snapshot",
        "cloud_evidence",
        "cloud_scan_import",
        "cloud_asset",
        "cloud_identity",
        "cloud_exposure",
        "cloud_observation",
        "cloud_vulnerability",
        "cloud_finding",
        "cloud_risk_item",
        "cloud_graph_node",
        "cloud_graph_edge",
        "cloud_attack_path",
        "cloud_forecast_scenario",
        "cloud_remediation",
        "cloud_limitation",
    )
    for table in tables:
        op.execute(
            sa.text(
                f"ALTER TABLE app_cloud.{table} ENABLE ROW LEVEL SECURITY;"
                f"ALTER TABLE app_cloud.{table} FORCE ROW LEVEL SECURITY;"
                f"CREATE POLICY tenant_app_isolation ON app_cloud.{table} "
                "USING (tenant_id = platform.current_tenant() "
                "AND app_id = NULLIF(current_setting('zogo.app_id', true), '')) "
                "WITH CHECK (tenant_id = platform.current_tenant() "
                "AND app_id = NULLIF(current_setting('zogo.app_id', true), ''))"
            )
        )
        op.execute(
            sa.text(
                f"GRANT USAGE ON SCHEMA app_cloud TO {APP_ROLE};"
                f"GRANT SELECT, INSERT ON app_cloud.{table} TO {APP_ROLE};"
                f"REVOKE DELETE, TRUNCATE ON app_cloud.{table} FROM {APP_ROLE}"
            )
        )
    op.execute(
        sa.text(
            "GRANT UPDATE (criticality, credential_check, criticality_set) "
            "ON app_cloud.cloud_repository TO zogo_app_cloud"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (status, provider_reference, verification_mission_id) "
            "ON app_cloud.cloud_finding TO zogo_app_cloud"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (status, provider_reference) "
            "ON app_cloud.cloud_remediation TO zogo_app_cloud"
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION app_cloud.trg_finding_resolved_guard_fn()
            RETURNS trigger LANGUAGE plpgsql AS $function$
            BEGIN
                IF NEW.status = 'resolved_verified' THEN
                    IF NEW.verification_mission_id IS NULL THEN
                        RAISE EXCEPTION 'resolved finding requires a verification mission';
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1
                        FROM platform.mission m
                        WHERE m.mission_id = NEW.verification_mission_id
                          AND m.tenant_id = NEW.tenant_id
                          AND m.app_id = NEW.app_id
                          AND m.mission_type = 'cloud_remediation_verify'
                          AND m.state = 'succeeded'
                          AND NOT EXISTS (
                              SELECT 1
                              FROM platform.mission_required_rule required_rule
                              LEFT JOIN platform.verification_check check_row
                                ON check_row.mission_id = required_rule.mission_id
                               AND check_row.rule_id = required_rule.rule_id
                               AND check_row.tenant_id = required_rule.tenant_id
                               AND check_row.app_id = required_rule.app_id
                              WHERE required_rule.mission_id = m.mission_id
                                AND required_rule.tenant_id = m.tenant_id
                                AND required_rule.app_id = m.app_id
                                AND required_rule.required
                                AND check_row.result IS DISTINCT FROM 'passed'
                          )
                    ) THEN
                        RAISE EXCEPTION 'resolved finding verification is not succeeded';
                    END IF;
                END IF;
                IF OLD.status = 'resolved_verified' AND NEW.status <> 'resolved_verified' THEN
                    RAISE EXCEPTION 'resolved_verified findings cannot revert';
                END IF;
                RETURN NEW;
            END
            $function$
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER trg_finding_resolved_guard "
            "BEFORE UPDATE OF status ON app_cloud.cloud_finding "
            "FOR EACH ROW EXECUTE FUNCTION app_cloud.trg_finding_resolved_guard_fn()"
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION app_cloud.trg_graph_edge_snapshot_fn()
            RETURNS trigger LANGUAGE plpgsql AS $function$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM app_cloud.cloud_graph_node n
                    WHERE n.node_id = NEW.from_node_id
                      AND n.snapshot_id = NEW.snapshot_id
                      AND n.tenant_id = NEW.tenant_id
                      AND n.app_id = NEW.app_id
                ) OR NOT EXISTS (
                    SELECT 1 FROM app_cloud.cloud_graph_node n
                    WHERE n.node_id = NEW.to_node_id
                      AND n.snapshot_id = NEW.snapshot_id
                      AND n.tenant_id = NEW.tenant_id
                      AND n.app_id = NEW.app_id
                ) THEN
                    RAISE EXCEPTION 'graph_scope_violation';
                END IF;
                RETURN NEW;
            END
            $function$
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER trg_graph_edge_snapshot "
            "BEFORE INSERT ON app_cloud.cloud_graph_edge "
            "FOR EACH ROW EXECUTE FUNCTION app_cloud.trg_graph_edge_snapshot_fn()"
        )
    )
    # Only this revision's own objects, still owned by the migration role.
    op.execute(
        sa.text(
            revoke_provider_access_sql(
                APP_SCHEMA,
                tables=tuple(tables),
                functions=("trg_finding_resolved_guard_fn", "trg_graph_edge_snapshot_fn"),
            )
        )
    )


def downgrade() -> None:
    for table in (
        "cloud_limitation",
        "cloud_remediation",
        "cloud_forecast_scenario",
        "cloud_attack_path",
        "cloud_graph_edge",
        "cloud_graph_node",
        "cloud_risk_item",
        "cloud_finding",
        "cloud_vulnerability",
        "cloud_observation",
        "cloud_exposure",
        "cloud_identity",
        "cloud_asset",
        "cloud_scan_import",
        "cloud_evidence",
        "cloud_snapshot",
        "cloud_repository",
    ):
        op.execute(sa.text(f"DROP TABLE IF EXISTS app_cloud.{table} CASCADE"))
    # Triggers, policies and indexes go with their tables; the trigger functions do not.
    op.execute(sa.text("DROP FUNCTION IF EXISTS app_cloud.trg_graph_edge_snapshot_fn() CASCADE"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS app_cloud.trg_finding_resolved_guard_fn() CASCADE"))
    op.execute(
        sa.text("ALTER TABLE platform.mission DROP CONSTRAINT IF EXISTS mission_tenant_app_id_key")
    )
    op.execute(sa.text("REVOKE ALL ON SCHEMA app_cloud FROM zogo_app_cloud"))
