"""extracciones: P3 sales confirmations extracted by the LLM, pending human review

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-07

Only the extracted text is stored, never the PDF (Neon free tier, ADR-012). Nothing becomes
an operation without approval; the reviewer's corrections are kept field by field as the
quality signal (ADR-003).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "extracciones",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("origen", sa.String(4), nullable=False),
        sa.Column("archivo_nombre", sa.String(200), nullable=True),
        sa.Column("texto_fuente", sa.Text(), nullable=False),
        # {"campos": {campo: {valor, evidencia, confianza, alertas}}, "alertas": [...]}: the
        # model's output after the deterministic validations (ADR-012).
        sa.Column("resultado_json", JSONB(), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("revisado_por", sa.String(120), nullable=True),
        sa.Column("revisado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_rechazo", sa.Text(), nullable=True),
        sa.Column(
            "operacion_id",
            UUID(as_uuid=True),
            sa.ForeignKey("operaciones.id"),
            nullable=True,
        ),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.CheckConstraint("origen IN ('pdf', 'mail')", name="ck_extracciones_origen"),
        sa.CheckConstraint(
            "estado IN ('pendiente_revision', 'aprobada', 'rechazada')",
            name="ck_extracciones_estado",
        ),
    )
    op.create_index("ix_extracciones_estado", "extracciones", ["estado", "created_at"])

    op.create_table(
        "extraccion_correcciones",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "extraccion_id",
            UUID(as_uuid=True),
            sa.ForeignKey("extracciones.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("campo", sa.String(30), nullable=False),
        # Canonical strings ("1500", "2026-12-03", productor id); NULL when the field was empty.
        sa.Column("valor_extraido", sa.Text(), nullable=True),
        sa.Column("valor_final", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("extraccion_id", "campo", name="uq_extraccion_correcciones_campo"),
    )


def downgrade() -> None:
    op.drop_table("extraccion_correcciones")
    op.drop_index("ix_extracciones_estado", table_name="extracciones")
    op.drop_table("extracciones")
