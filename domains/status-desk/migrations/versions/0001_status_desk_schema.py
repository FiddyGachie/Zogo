"""Create the Status Desk schema, role and tables."""

from __future__ import annotations

import os

from alembic import op
import sqlalchemy as sa


revision = "0001_status_desk"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("CREATE SCHEMA IF NOT EXISTS app_status_desk"))
    password = os.environ.get("ZOGO_APP_ROLE_PASSWORD_STATUS_DESK", "")
    bind.execute(sa.text("SELECT set_config('zogo.role_password', :password, true)"), {"password": password})
    bind.execute(sa.text("""
    DO $do$
    DECLARE pw text := current_setting('zogo.role_password', true);
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'zogo_app_status_desk') THEN
        EXECUTE format('CREATE ROLE zogo_app_status_desk LOGIN PASSWORD %L', pw);
      ELSE
        EXECUTE format('ALTER ROLE zogo_app_status_desk LOGIN PASSWORD %L', pw);
      END IF;
    END
    $do$;
    """))
    op.create_table(
        "component",
        sa.Column("component_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("app_id", sa.String(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('operational','degraded','outage')", name="ck_component_status"),
        schema="app_status_desk",
    )
    op.create_table(
        "notice",
        sa.Column("notice_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("app_id", sa.String(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_sha256", sa.String(length=64), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_status_desk_notice_idempotency"),
        schema="app_status_desk",
    )
    bind.execute(sa.text("ALTER TABLE app_status_desk.component FORCE ROW LEVEL SECURITY"))
    bind.execute(sa.text("ALTER TABLE app_status_desk.notice FORCE ROW LEVEL SECURITY"))
    bind.execute(sa.text("""
    CREATE POLICY status_desk_component_tenant ON app_status_desk.component
    USING (tenant_id = current_setting('zogo.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('zogo.tenant_id', true)::uuid)
    """))
    bind.execute(sa.text("""
    CREATE POLICY status_desk_notice_tenant ON app_status_desk.notice
    USING (tenant_id = current_setting('zogo.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('zogo.tenant_id', true)::uuid)
    """))
    bind.execute(sa.text("GRANT USAGE ON SCHEMA app_status_desk TO zogo_app_status_desk"))
    bind.execute(sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app_status_desk TO zogo_app_status_desk"))


def downgrade() -> None:
    op.drop_table("notice", schema="app_status_desk")
    op.drop_table("component", schema="app_status_desk")
    op.execute(sa.text("DROP ROLE IF EXISTS zogo_app_status_desk"))
