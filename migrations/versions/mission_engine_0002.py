"""Agent-run persistence additions.

Revision ID: mission_engine_0002
Revises: mission_engine_0001
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "mission_engine_0002"
down_revision: str | None = "mission_engine_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Composite foreign keys need a unique key over exactly the referenced columns.
    op.execute(
        sa.text(
            """
            DO $zogo$
            BEGIN
              IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'mission_scope_unique'
                  AND conrelid = 'platform.mission'::regclass
              ) THEN
                ALTER TABLE platform.mission
                  ADD CONSTRAINT mission_scope_unique UNIQUE (mission_id, tenant_id, app_id);
              END IF;
            END
            $zogo$
            """
        )
    )
    op.create_table(
        "agent_run",
        sa.Column("agent_run_id", sa.UUID(), primary_key=True),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("task_id", sa.UUID()),
        sa.Column("agent_name", sa.Text(), nullable=False),
        sa.Column("agent_id", sa.Text(), nullable=False),
        sa.Column("model_profile", sa.Text()),
        sa.Column("correlation_id", sa.Text()),
        sa.Column("parent_run_id", sa.UUID()),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("outcome", sa.Text()),
        sa.Column("tokens_in", sa.Integer()),
        sa.Column("tokens_out", sa.Integer()),
        sa.Column("usage", sa.JSON()),
        sa.Column("error_code", sa.Text()),
        sa.CheckConstraint(
            "agent_id ~ '^[a-zA-Z0-9_-]{1,64}$'",
            name="agent_run_agent_id_format",
        ),
        sa.UniqueConstraint(
            "agent_run_id", "tenant_id", "app_id", "mission_id", name="agent_run_scope_unique"
        ),
        sa.ForeignKeyConstraint(
            ("mission_id", "tenant_id", "app_id"),
            (
                "platform.mission.mission_id",
                "platform.mission.tenant_id",
                "platform.mission.app_id",
            ),
            name="agent_run_mission_scope",
        ),
        sa.ForeignKeyConstraint(
            ("parent_run_id", "tenant_id", "app_id", "mission_id"),
            (
                "platform.agent_run.agent_run_id",
                "platform.agent_run.tenant_id",
                "platform.agent_run.app_id",
                "platform.agent_run.mission_id",
            ),
            name="agent_run_parent_scope",
        ),
        schema="platform",
    )

    op.create_table(
        "tool_invocation",
        sa.Column("invocation_id", sa.UUID(), primary_key=True),
        sa.Column("mission_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("agent_run_id", sa.UUID()),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("tool_version", sa.Text()),
        sa.Column("input_hash", sa.Text()),
        sa.Column("redacted_input_summary", sa.Text()),
        sa.Column("result_ref", sa.JSON()),
        sa.Column("status", sa.Text()),
        sa.Column("error_code", sa.Text()),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("correlation_id", sa.Text()),
        sa.ForeignKeyConstraint(
            ("mission_id", "tenant_id", "app_id"),
            (
                "platform.mission.mission_id",
                "platform.mission.tenant_id",
                "platform.mission.app_id",
            ),
            name="tool_invocation_mission_scope",
        ),
        sa.ForeignKeyConstraint(
            ("agent_run_id", "tenant_id", "app_id", "mission_id"),
            (
                "platform.agent_run.agent_run_id",
                "platform.agent_run.tenant_id",
                "platform.agent_run.app_id",
                "platform.agent_run.mission_id",
            ),
            name="tool_invocation_agent_run_scope",
        ),
        schema="platform",
    )

    for table in ("agent_run", "tool_invocation"):
        op.execute(sa.text(f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY tenant_app_isolation ON platform.{table}
                USING (
                    tenant_id = NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
                    AND app_id = NULLIF(current_setting('zogo.app_id', true), '')
                )
                WITH CHECK (
                    tenant_id = NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
                    AND app_id = NULLIF(current_setting('zogo.app_id', true), '')
                )
                """
            )
        )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION platform.trg_agent_run_update_once()
            RETURNS trigger LANGUAGE plpgsql AS $function$
            BEGIN
                IF OLD.ended_at IS NOT NULL THEN
                    RAISE EXCEPTION 'agent run can end only once';
                END IF;
                IF NEW.ended_at IS NULL THEN
                    RAISE EXCEPTION 'agent run ended_at is required';
                END IF;
                RETURN NEW;
            END
            $function$
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER trg_agent_run_update_once BEFORE UPDATE "
            "ON platform.agent_run FOR EACH ROW "
            "EXECUTE FUNCTION platform.trg_agent_run_update_once()"
        )
    )

    op.execute(sa.text("REVOKE ALL ON platform.agent_run FROM zogo_app_cloud"))
    op.execute(sa.text("REVOKE ALL ON platform.agent_run FROM zogo_app_home"))
    op.execute(sa.text("GRANT SELECT, INSERT ON platform.agent_run TO zogo_app_cloud"))
    op.execute(sa.text("GRANT SELECT, INSERT ON platform.agent_run TO zogo_app_home"))
    op.execute(
        sa.text(
            "GRANT UPDATE (ended_at, outcome, tokens_in, tokens_out, usage, error_code) "
            "ON platform.agent_run TO zogo_app_cloud"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (ended_at, outcome, tokens_in, tokens_out, usage, error_code) "
            "ON platform.agent_run TO zogo_app_home"
        )
    )
    op.execute(sa.text("GRANT SELECT, INSERT ON platform.tool_invocation TO zogo_app_cloud"))
    op.execute(sa.text("GRANT SELECT, INSERT ON platform.tool_invocation TO zogo_app_home"))
    # Only this revision's own objects, still owned by the migration role.
    op.execute(
        sa.text(
            revoke_provider_access_sql(
                "platform",
                tables=("agent_run", "tool_invocation"),
                functions=("trg_agent_run_update_once",),
            )
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_agent_run_update_once ON platform.agent_run"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS platform.trg_agent_run_update_once()"))
    op.execute(sa.text("DROP TABLE IF EXISTS platform.tool_invocation CASCADE"))
    op.execute(sa.text("DROP TABLE IF EXISTS platform.agent_run CASCADE"))
    op.execute(
        sa.text("ALTER TABLE platform.mission DROP CONSTRAINT IF EXISTS mission_scope_unique")
    )
