"""documentos and chunks for RAG over public regulations, with an HNSW cosine index

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 768  # app.llm.base.EMBEDDING_DIMENSIONS at the time of this migration


def upgrade() -> None:
    op.create_table(
        "documentos",
        sa.Column("id", sa.Integer(), primary_key=True),
        # File name in data/normas/: the natural key used by the idempotent ingestion.
        sa.Column("archivo", sa.String(200), nullable=False, unique=True),
        sa.Column("titulo", sa.String(200), nullable=False),
        # Short label the assistant uses in citations, e.g. "Norma XVII Soja".
        sa.Column("cita", sa.String(80), nullable=False),
        sa.Column("organismo", sa.String(120), nullable=False),
        sa.Column("url_fuente", sa.String(300), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("fecha_descarga", sa.Date(), nullable=False),
        # Grains the document applies to; empty = general (matches every grain filter).
        sa.Column("granos", ARRAY(sa.String(10)), nullable=False, server_default=sa.text("'{}'")),
        # SHA-256 of the extracted text: a changed PDF re-chunks, an unchanged one is kept.
        sa.Column("sha256", sa.String(64), nullable=False),
    )

    op.create_table(
        "chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "documento_id",
            sa.Integer(),
            sa.ForeignKey("documentos.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("seccion", sa.String(80), nullable=False),
        sa.Column("pagina_desde", sa.Integer(), nullable=False),
        sa.Column("pagina_hasta", sa.Integer(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        # Text extracted from a table (often scrambled). Kept, but left out of RAG answers
        # by default: numeric shrink values come from config/ via a tool (ADR-010).
        sa.Column("es_tabla", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=True),
        sa.UniqueConstraint("documento_id", "orden", name="uq_chunks_documento_orden"),
        sa.CheckConstraint("pagina_desde <= pagina_hasta", name="ck_chunks_paginas"),
    )
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks")
    op.drop_table("chunks")
    op.drop_table("documentos")
