"""briefs: generated daily market reports (history and same-day cache)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "briefs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        # Day the report is for (Buenos Aires calendar) and date of the newest price in it.
        sa.Column("brief_date", sa.Date(), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("titulo", sa.Text(), nullable=False),
        sa.Column("bullets", JSONB(), nullable=False),
        sa.Column("cierre", sa.Text(), nullable=False),
        sa.Column("cifras_usadas", JSONB(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("texto_telegram", sa.Text(), nullable=False),
        sa.Column("fallback", sa.Boolean(), nullable=False),
        sa.Column("fallback_reason", sa.Text(), nullable=True),
        sa.Column("stale", sa.Boolean(), nullable=False),
        sa.Column("llm_attempts", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
    )
    op.create_index("ix_briefs_brief_date", "briefs", ["brief_date"])


def downgrade() -> None:
    op.drop_index("ix_briefs_brief_date", table_name="briefs")
    op.drop_table("briefs")
