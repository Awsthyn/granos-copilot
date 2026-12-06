"""agent_runs.borradores_descartados: model drafts rejected by the answer check

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # [{"etapa": "primer intento" | "reintento", "texto": ..., "motivos": [...]}]: every draft
    # not shown as written. Input for evals and prompt tuning; never shown to users.
    op.add_column(
        "agent_runs",
        sa.Column(
            "borradores_descartados",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "borradores_descartados")
