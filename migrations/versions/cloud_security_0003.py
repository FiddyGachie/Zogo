"""ZOGO Cloud code ZIP upload and server-side analysis storage (task 37.2).

Revision ID: cloud_security_0003
Revises: home_safety_0002

Placed at the single Alembic head (conflict K13). The requirements name a ``cloud_security_0002``
that does not exist in this repository, and ``home_safety_0001``, ``mission_engine_0003`` and
``mission_engine_0004`` already follow ``cloud_security_0001``, so no Cloud revision can be
inserted into the middle of an applied chain. This revision does not invent ``0002`` content.
It touches nothing that an applied revision created except through additive ``ALTER``
statements, and the downgrade restores the exact earlier definitions.

Adds:

* ``app_cloud.cloud_zip_upload`` and ``app_cloud.cloud_analysis_run`` with composite tenant keys,
  forced ``tenant_app_isolation`` RLS (``platform.current_tenant()`` and
  ``platform.current_app()``), SELECT and INSERT for ``zogo_app_cloud``, column-level UPDATE for
  the mutable status columns only, and no DELETE or TRUNCATE.
* ``cloud_snapshot.snapshot_digest`` (``sha256:`` + 64 hex) with the CHECK that exactly one of
  ``commit_sha`` and ``snapshot_digest`` is set. ``commit_sha`` becomes nullable.
* ``cloud_scan_import.origin`` (``imported`` or ``server_analysis``), plus ``snapshot_id`` and
  ``analysis_run_id`` so that the unique key (``snapshot_id``, ``analysis_run_id``,
  ``tool_name``) makes a retried ``audit`` Task write each server-analysis import once.
* ``cloud_repository.credential_ref`` becomes nullable for ``zip_upload`` only (a ZIP connection
  has no credential reference).
* Extended CHECKs: ``provider_id`` (``zip_upload``), scan ``format`` (``osv_batch``), Limitation
  codes and observation types (``zip_summary``, ``analysis_summary``).

There is no database CHECK on an Evidence_Item source type, so the ``server_analysis`` source type
and its Max_Age need no schema change here (they are code and settings, task 37.1).

Downgrade: the new tables are dropped and the earlier CHECKs and NOT NULL constraints are
restored. If rows that the earlier schema cannot hold exist (a ``zip_upload`` repository, a
digest-only snapshot, an ``osv_batch`` import, a new Limitation code or observation type), the
restoring ``ADD CONSTRAINT`` fails and PostgreSQL rolls the whole downgrade back: nothing is
deleted silently.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "cloud_security_0003"
down_revision: str | None = "home_safety_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "app_cloud"
APP_ROLE = "zogo_app_cloud"
HOME_ROLE = "zogo_app_home"

NEW_TABLES: tuple[str, ...] = ("cloud_zip_upload", "cloud_analysis_run")

# CHECK expressions as created by cloud_security_0001 (restored verbatim on downgrade).
_OLD_PROVIDER = "provider_id in ('github','local_fixture')"
_NEW_PROVIDER = "provider_id in ('github','local_fixture','zip_upload')"
_OLD_FORMAT = "format in ('sarif','pip_audit','npm_audit','known_exploited')"
_NEW_FORMAT = "format in ('sarif','pip_audit','npm_audit','known_exploited','osv_batch')"
_OLD_LIMITATION_CODES = (
    "'runtime_telemetry_not_collected','no_scan_imported','scan_stale',"
    "'scan_time_unknown','scan_commit_mismatch','scan_record_unmatched',"
    "'exploit_status_unknown','manifest_unsupported','manifest_unpinned','files_skipped',"
    "'evidence_stale','criticality_defaulted','token_permissions_assumed',"
    "'credential_scope_unverified','visibility_unknown','explanation_unavailable'"
)
_NEW_LIMITATION_CODES = (
    _OLD_LIMITATION_CODES + ",'server_analysis_not_run','analysis_scope_dependencies_only',"
    "'snapshot_is_archive_hash','zip_files_excluded','analysis_unavailable',"
    "'advisory_data_unavailable','packages_not_audited','analysis_sandbox_partial'"
)
_OLD_OBSERVATION_TYPES = (
    "'file_skipped','config_parse_failed','manifest_entry_unresolved',"
    "'manifest_unsupported','lockfile_version_unsupported','scan_record_unmatched',"
    "'version_comparison_failed','workflow_trigger','secret_allowlisted',"
    "'paths_truncated','repository_summary'"
)
_NEW_OBSERVATION_TYPES = _OLD_OBSERVATION_TYPES + ",'zip_summary','analysis_summary'"
_OLD_CREDENTIAL_REF = "credential_ref ~ '^[A-Z][A-Z0-9_]{2,63}$'"
_NEW_CREDENTIAL_REF = (
    "(provider_id = 'zip_upload' AND credential_ref IS NULL) "
    "OR (provider_id <> 'zip_upload' AND credential_ref IS NOT NULL "
    "AND credential_ref ~ '^[A-Z][A-Z0-9_]{2,63}$')"
)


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


def _replace_check(table: str, name: str, expression: str) -> None:
    op.execute(sa.text(f"ALTER TABLE {SCHEMA}.{table} DROP CONSTRAINT IF EXISTS {name}"))
    op.execute(sa.text(f"ALTER TABLE {SCHEMA}.{table} ADD CONSTRAINT {name} CHECK ({expression})"))


def upgrade() -> None:
    # 1. cloud_snapshot: ZIP digest identity.
    op.add_column("cloud_snapshot", sa.Column("snapshot_digest", sa.Text()), schema=SCHEMA)
    op.alter_column("cloud_snapshot", "commit_sha", nullable=True, schema=SCHEMA)
    op.create_check_constraint(
        "cloud_snapshot_digest",
        "cloud_snapshot",
        "snapshot_digest IS NULL OR snapshot_digest ~ '^sha256:[0-9a-f]{64}$'",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "cloud_snapshot_identity",
        "cloud_snapshot",
        "(commit_sha IS NULL) <> (snapshot_digest IS NULL)",
        schema=SCHEMA,
    )

    # 2. cloud_repository: zip_upload provider, no credential reference for it.
    _replace_check("cloud_repository", "cloud_repository_provider", _NEW_PROVIDER)
    op.alter_column("cloud_repository", "credential_ref", nullable=True, schema=SCHEMA)
    _replace_check("cloud_repository", "repository_credential_ref", _NEW_CREDENTIAL_REF)

    # 3. New tables.
    op.create_table(
        "cloud_zip_upload",
        *_common_columns(),
        sa.Column("upload_id", sa.UUID(), primary_key=True),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("zip_sha256", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("object_state", sa.Text(), nullable=False, server_default="stored"),
        sa.Column("uploader_issuer", sa.Text(), nullable=False),
        sa.Column("uploader_subject", sa.Text(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_count", sa.Integer()),
        sa.Column("extracted_file_count", sa.Integer()),
        sa.Column("extracted_bytes", sa.BigInteger()),
        sa.Column("unpack_status", sa.Text(), nullable=False, server_default="pending"),
        sa.CheckConstraint("zip_sha256 ~ '^[0-9a-f]{64}$'", name="cloud_zip_upload_sha256"),
        sa.CheckConstraint("size_bytes > 0", name="cloud_zip_upload_size"),
        sa.CheckConstraint(
            "object_state in ('stored','deleted','expired')", name="cloud_zip_upload_state"
        ),
        sa.CheckConstraint(
            "unpack_status in ('pending','unpacked','failed')", name="cloud_zip_upload_unpack"
        ),
        sa.CheckConstraint("retention_until >= received_at", name="cloud_zip_upload_retention"),
        sa.CheckConstraint(
            "(entry_count IS NULL OR entry_count >= 0) "
            "AND (extracted_file_count IS NULL OR extracted_file_count >= 0) "
            "AND (extracted_bytes IS NULL OR extracted_bytes >= 0)",
            name="cloud_zip_upload_counts",
        ),
        sa.UniqueConstraint(
            "tenant_id", "app_id", "upload_id", name="cloud_zip_upload_tenant_app_id_key"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "app_id", "repository_id"],
            [
                f"{SCHEMA}.cloud_repository.tenant_id",
                f"{SCHEMA}.cloud_repository.app_id",
                f"{SCHEMA}.cloud_repository.repository_id",
            ],
            name="zip_upload_repository_scope",
        ),
        schema=SCHEMA,
    )
    op.create_table(
        "cloud_analysis_run",
        *_common_columns(),
        sa.Column("analysis_run_id", sa.UUID(), primary_key=True),
        sa.Column("snapshot_id", sa.UUID()),
        sa.Column("upload_id", sa.UUID(), nullable=False),
        sa.Column("analysis_status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("reason_code", sa.Text()),
        sa.Column("ecosystem_results", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("analyser_runs", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("sandbox_profile", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("analysis_finished_at", sa.DateTime(timezone=True)),
        sa.Column("limits_hit", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "analysis_status in ('queued','unpacking','analysing','done','failed','skipped')",
            name="cloud_analysis_run_status",
        ),
        sa.CheckConstraint(
            "reason_code IS NULL OR reason_code ~ '^[a-z][a-z0-9_]{0,63}$'",
            name="cloud_analysis_run_reason",
        ),
        sa.CheckConstraint(
            "sandbox_profile IS NULL OR sandbox_profile in "
            "('linux_landlock_rlimits','linux_rlimits_proxy','windows_job_object_proxy',"
            "'unsupported')",
            name="cloud_analysis_run_profile",
        ),
        sa.UniqueConstraint(
            "tenant_id", "app_id", "analysis_run_id", name="cloud_analysis_run_tenant_app_id_key"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "app_id",
            "snapshot_id",
            "analysis_run_id",
            name="cloud_analysis_run_snapshot_id_key",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "app_id", "snapshot_id"],
            [
                f"{SCHEMA}.cloud_snapshot.tenant_id",
                f"{SCHEMA}.cloud_snapshot.app_id",
                f"{SCHEMA}.cloud_snapshot.snapshot_id",
            ],
            name="analysis_run_snapshot_scope",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "app_id", "upload_id"],
            [
                f"{SCHEMA}.cloud_zip_upload.tenant_id",
                f"{SCHEMA}.cloud_zip_upload.app_id",
                f"{SCHEMA}.cloud_zip_upload.upload_id",
            ],
            name="analysis_run_upload_scope",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "cloud_zip_upload_repository_hash",
        "cloud_zip_upload",
        ["repository_id", "zip_sha256"],
        schema=SCHEMA,
    )
    op.create_index(
        "cloud_zip_upload_retention_sweep",
        "cloud_zip_upload",
        ["retention_until"],
        schema=SCHEMA,
        postgresql_where=sa.text("object_state = 'stored'"),
    )
    op.create_index("cloud_analysis_run_upload", "cloud_analysis_run", ["upload_id"], schema=SCHEMA)
    op.create_index(
        "cloud_analysis_run_snapshot", "cloud_analysis_run", ["snapshot_id"], schema=SCHEMA
    )

    # 4. cloud_scan_import: origin, analysis linkage, osv_batch, idempotency key.
    op.add_column(
        "cloud_scan_import",
        sa.Column("origin", sa.Text(), nullable=False, server_default="imported"),
        schema=SCHEMA,
    )
    op.add_column("cloud_scan_import", sa.Column("snapshot_id", sa.UUID()), schema=SCHEMA)
    op.add_column("cloud_scan_import", sa.Column("analysis_run_id", sa.UUID()), schema=SCHEMA)
    _replace_check("cloud_scan_import", "cloud_scan_format", _NEW_FORMAT)
    op.create_check_constraint(
        "cloud_scan_origin",
        "cloud_scan_import",
        "origin in ('imported','server_analysis')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "cloud_scan_origin_analysis",
        "cloud_scan_import",
        "(origin = 'server_analysis') = (snapshot_id IS NOT NULL AND analysis_run_id IS NOT NULL) "
        "AND (origin = 'server_analysis' OR (snapshot_id IS NULL AND analysis_run_id IS NULL))",
        schema=SCHEMA,
    )
    op.create_foreign_key(
        "scan_analysis_run_scope",
        "cloud_scan_import",
        "cloud_analysis_run",
        ["tenant_id", "app_id", "snapshot_id", "analysis_run_id"],
        ["tenant_id", "app_id", "snapshot_id", "analysis_run_id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.create_unique_constraint(
        "cloud_scan_import_analysis_tool_key",
        "cloud_scan_import",
        ["snapshot_id", "analysis_run_id", "tool_name"],
        schema=SCHEMA,
    )

    # 5. Limitation codes and observation types.
    _replace_check("cloud_limitation", "limitation_code", f"code in ({_NEW_LIMITATION_CODES})")
    _replace_check(
        "cloud_observation",
        "cloud_observation_type",
        f"observation_type in ({_NEW_OBSERVATION_TYPES})",
    )
    op.create_index(
        "cloud_observation_zip_summary_once",
        "cloud_observation",
        ["snapshot_id", "observation_type"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("observation_type in ('zip_summary','analysis_summary')"),
    )

    # 6. Forced RLS and least-privilege grants for the two new tables.
    for table in NEW_TABLES:
        op.execute(sa.text(f"ALTER TABLE {SCHEMA}.{table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {SCHEMA}.{table} FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_app_isolation ON {SCHEMA}.{table}"))
        op.execute(
            sa.text(
                f"CREATE POLICY tenant_app_isolation ON {SCHEMA}.{table} "
                "USING (tenant_id = platform.current_tenant() "
                "AND app_id = platform.current_app()) "
                "WITH CHECK (tenant_id = platform.current_tenant() "
                "AND app_id = platform.current_app())"
            )
        )
        # Default privileges of platform_0001 would grant DELETE and UPDATE: clear, then grant.
        op.execute(sa.text(f"REVOKE ALL ON {SCHEMA}.{table} FROM {APP_ROLE}, {HOME_ROLE}"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON {SCHEMA}.{table} TO {APP_ROLE}"))
    op.execute(
        sa.text(
            f"GRANT UPDATE (object_state, entry_count, extracted_file_count, extracted_bytes, "
            f"unpack_status) ON {SCHEMA}.cloud_zip_upload TO {APP_ROLE}"
        )
    )
    op.execute(
        sa.text(
            f"GRANT UPDATE (snapshot_id, analysis_status, reason_code, ecosystem_results, "
            f"analyser_runs, sandbox_profile, started_at, analysis_finished_at, limits_hit) "
            f"ON {SCHEMA}.cloud_analysis_run TO {APP_ROLE}"
        )
    )
    # Last statement that touches the new tables, while the migration role still owns them.
    op.execute(sa.text(revoke_provider_access_sql(SCHEMA, tables=NEW_TABLES)))


def downgrade() -> None:
    # Reverse order of the upgrade. Policies, indexes and grants go with the dropped tables.
    op.drop_index(
        "cloud_observation_zip_summary_once", table_name="cloud_observation", schema=SCHEMA
    )
    _replace_check(
        "cloud_observation",
        "cloud_observation_type",
        f"observation_type in ({_OLD_OBSERVATION_TYPES})",
    )
    _replace_check("cloud_limitation", "limitation_code", f"code in ({_OLD_LIMITATION_CODES})")

    op.drop_constraint(
        "cloud_scan_import_analysis_tool_key", "cloud_scan_import", schema=SCHEMA, type_="unique"
    )
    op.drop_constraint(
        "scan_analysis_run_scope", "cloud_scan_import", schema=SCHEMA, type_="foreignkey"
    )
    op.drop_constraint(
        "cloud_scan_origin_analysis", "cloud_scan_import", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("cloud_scan_origin", "cloud_scan_import", schema=SCHEMA, type_="check")
    _replace_check("cloud_scan_import", "cloud_scan_format", _OLD_FORMAT)
    op.drop_column("cloud_scan_import", "analysis_run_id", schema=SCHEMA)
    op.drop_column("cloud_scan_import", "snapshot_id", schema=SCHEMA)
    op.drop_column("cloud_scan_import", "origin", schema=SCHEMA)

    op.execute(sa.text(f"DROP TABLE IF EXISTS {SCHEMA}.cloud_analysis_run CASCADE"))
    op.execute(sa.text(f"DROP TABLE IF EXISTS {SCHEMA}.cloud_zip_upload CASCADE"))

    # Restoring these fails (and rolls back the whole downgrade) while ZIP rows still exist.
    _replace_check("cloud_repository", "repository_credential_ref", _OLD_CREDENTIAL_REF)
    op.alter_column("cloud_repository", "credential_ref", nullable=False, schema=SCHEMA)
    _replace_check("cloud_repository", "cloud_repository_provider", _OLD_PROVIDER)

    op.drop_constraint("cloud_snapshot_identity", "cloud_snapshot", schema=SCHEMA, type_="check")
    op.drop_constraint("cloud_snapshot_digest", "cloud_snapshot", schema=SCHEMA, type_="check")
    op.drop_column("cloud_snapshot", "snapshot_digest", schema=SCHEMA)
    op.alter_column("cloud_snapshot", "commit_sha", nullable=False, schema=SCHEMA)
