"""Let the platform role read the Alembic revision for the readiness check (task 13.1).

Revision ID: platform_0002
Revises: platform_0001
Create Date: 2026-01-02

Grants exactly two privileges to ``zogo_platform``: ``USAGE`` on the schema ``zogo_migrations``
and ``SELECT`` on the single column ``version_num`` of ``zogo_migrations.alembic_version``. No
write privilege, no other role and no other object is touched, and no role attribute is changed.
The schema and the version table exist before any revision runs (``skeleton/migrations/env.py`` and
Alembic create them). Downgrade revokes both privileges and leaves the schema and table in place.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "platform_0002"
down_revision: str | None = "platform_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE = (
    "GRANT USAGE ON SCHEMA zogo_migrations TO zogo_platform",
    "GRANT SELECT (version_num) ON zogo_migrations.alembic_version TO zogo_platform",
)
_DOWNGRADE = (
    "REVOKE SELECT (version_num) ON zogo_migrations.alembic_version FROM zogo_platform",
    "REVOKE USAGE ON SCHEMA zogo_migrations FROM zogo_platform",
)


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(sa.text(statement))
