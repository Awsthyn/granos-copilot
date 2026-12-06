"""agent: runs and steps log, per-IP rate limit, read-only role for tools, name search

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06

`granos_readonly` is a NOLOGIN group role: it holds the grants. The login role that
DATABASE_URL_READONLY uses is created by hand (it carries a password, which never goes into a
migration) and made a member of this one; see README, "Usuario de solo lectura".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READONLY_ROLE = "granos_readonly"
# Only what the agent's tools read. Not llm_calls, briefs or the agent's own tables.
READONLY_TABLES = (
    "granos",
    "precios",
    "v_ultimo_precio",
    "productores",
    "v_posicion_productor",
    "estimaciones_agricolas",
    "documentos",
    "chunks",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

    # Roles are cluster-wide: the role may exist already (another database, a re-run).
    op.execute(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{READONLY_ROLE}') THEN
                CREATE ROLE {READONLY_ROLE} NOLOGIN;
            END IF;
        END
        $$
    """)
    op.execute(f"GRANT USAGE ON SCHEMA public TO {READONLY_ROLE}")
    op.execute(f"GRANT SELECT ON {', '.join(READONLY_TABLES)} TO {READONLY_ROLE}")

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pregunta", sa.Text(), nullable=False),
        # Normalized question + prompt version + model: identical questions share it (cache).
        sa.Column("cache_key", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("pasos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("respuesta", sa.Text(), nullable=True),
        sa.Column("fuentes", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        # Numbers taken out of the answer because no tool result backed them.
        sa.Column(
            "cifras_quitadas", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("reintentos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_type", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "estado IN ('en_curso', 'ok', 'max_pasos', 'no_verificada', 'error')",
            name="ck_agent_runs_estado",
        ),
    )
    op.create_index("ix_agent_runs_cache", "agent_runs", ["cache_key", "created_at"])

    op.create_table(
        "agent_steps",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "run_id",
            sa.BigInteger(),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("paso", sa.Integer(), nullable=False),  # model turn, 1..MAX_STEPS
        sa.Column("tool", sa.String(40), nullable=False),
        sa.Column("argumentos", JSONB(), nullable=False),
        sa.Column("resumen", sa.Text(), nullable=False),  # truncated result or error
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
    )

    # Fixed-window counter per client. The key is a hash of the IP, and rows older than the
    # window are deleted on each request: no IP is kept beyond the window.
    op.create_table(
        "agent_rate_limits",
        sa.Column("client_key", sa.String(64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("client_key", "window_start", name="pk_agent_rate_limits"),
    )


def downgrade() -> None:
    op.drop_table("agent_rate_limits")
    op.drop_table("agent_steps")
    op.drop_index("ix_agent_runs_cache", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.execute(f"REVOKE SELECT ON {', '.join(READONLY_TABLES)} FROM {READONLY_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {READONLY_ROLE}")
    # The role is left in place: login roles of other databases may still be members of it.
