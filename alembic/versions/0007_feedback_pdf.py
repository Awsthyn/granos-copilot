"""agent_feedback (thumbs up/down per agent run) and extraccion_archivos (PDF kept until review)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07

The PDF of an extraction is kept only while it waits for review and deleted when it is
approved or rejected (ADR-013), so the reviewer can see the original document.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA, UUID

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # One opinion per run: a second vote replaces the first.
    op.create_table(
        "agent_feedback",
        sa.Column(
            "run_id",
            sa.BigInteger(),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("valor", sa.String(10), nullable=False),
        sa.Column("comentario", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("valor IN ('positivo', 'negativo')", name="ck_agent_feedback_valor"),
    )

    op.create_table(
        "extraccion_archivos",
        sa.Column(
            "extraccion_id",
            UUID(as_uuid=True),
            sa.ForeignKey("extracciones.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("contenido", BYTEA(), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("extraccion_archivos")
    op.drop_table("agent_feedback")
