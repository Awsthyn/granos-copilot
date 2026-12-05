"""core schema: grains, prices, producers, operations, crop estimates, llm_calls, views

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRANOS_SEED = [
    {"codigo": "soja", "nombre": "Soja"},
    {"codigo": "maiz", "nombre": "Maíz"},
    {"codigo": "trigo", "nombre": "Trigo"},
    {"codigo": "girasol", "nombre": "Girasol"},
]

# Sold position per producer, grain and operation type. Annulled operations are excluded;
# `toneladas_pendientes` are tons of operations still `confirmada` (not yet delivered).
V_POSICION_PRODUCTOR = """
CREATE VIEW v_posicion_productor AS
SELECT
    o.productor_id,
    p.razon_social,
    g.codigo AS grano,
    o.tipo,
    count(*) AS operaciones,
    sum(o.toneladas) AS toneladas_vendidas,
    coalesce(sum(o.toneladas) FILTER (WHERE o.estado = 'entregada'), 0) AS toneladas_entregadas,
    coalesce(sum(o.toneladas) FILTER (WHERE o.estado = 'confirmada'), 0) AS toneladas_pendientes
FROM operaciones o
JOIN productores p ON p.id = o.productor_id
JOIN granos g ON g.id = o.grano_id
WHERE o.estado <> 'anulada'
GROUP BY o.productor_id, p.razon_social, g.codigo, o.tipo
"""

# Latest stored price for each series (grain, type, plaza, position). An expired futures
# position keeps its last settlement: filter on `fecha` when only current data is wanted.
V_ULTIMO_PRECIO = """
CREATE VIEW v_ultimo_precio AS
SELECT DISTINCT ON (pr.grano_id, pr.tipo, pr.plaza, pr.posicion)
    g.codigo AS grano,
    pr.tipo,
    pr.plaza,
    pr.posicion,
    pr.fecha,
    pr.precio,
    pr.moneda,
    pr.fuente,
    pr.es_ilustrativo
FROM precios pr
JOIN granos g ON g.id = pr.grano_id
ORDER BY pr.grano_id, pr.tipo, pr.plaza, pr.posicion, pr.fecha DESC
"""

# Change of each price against the previous stored date of the same series and currency.
# Prices exist only for trading days, so the previous row is the previous available business
# day (holidays and days without quotes are skipped). First row of a series: NULL change.
V_VARIACION_DIARIA = """
CREATE VIEW v_variacion_diaria AS
WITH serie AS (
    SELECT
        pr.*,
        lag(pr.fecha) OVER w AS fecha_anterior,
        lag(pr.precio) OVER w AS precio_anterior
    FROM precios pr
    WINDOW w AS (PARTITION BY pr.grano_id, pr.tipo, pr.plaza, pr.posicion, pr.moneda
                 ORDER BY pr.fecha)
)
SELECT
    g.codigo AS grano,
    s.tipo,
    s.plaza,
    s.posicion,
    s.moneda,
    s.fecha,
    s.precio,
    s.fecha_anterior,
    s.precio_anterior,
    s.precio - s.precio_anterior AS variacion_abs,
    round((s.precio - s.precio_anterior) / nullif(s.precio_anterior, 0) * 100, 2)
        AS variacion_pct,
    s.fuente,
    s.es_ilustrativo
FROM serie s
JOIN granos g ON g.id = s.grano_id
"""

VIEW_COMMENTS = {
    "v_posicion_productor": (
        "Toneladas vendidas por productor, grano y tipo (sin anuladas); pendientes = confirmadas"
        " no entregadas."
    ),
    "v_ultimo_precio": "Último precio guardado por grano, tipo, plaza y posición.",
    "v_variacion_diaria": (
        "Variación absoluta y porcentual contra la fecha anterior disponible de la misma serie."
    ),
}


def upgrade() -> None:
    # pgvector is used by the RAG tables (P2); enabling it here keeps one place for extensions.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    granos = op.create_table(
        "granos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("codigo", sa.String(10), nullable=False, unique=True),
        sa.Column("nombre", sa.String(40), nullable=False),
        sa.CheckConstraint(
            "codigo IN ('soja', 'maiz', 'trigo', 'girasol')", name="ck_granos_codigo"
        ),
    )
    op.bulk_insert(granos, GRANOS_SEED)

    op.create_table(
        "precios",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("fecha", sa.Date(), nullable=False),
        sa.Column("grano_id", sa.Integer(), sa.ForeignKey("granos.id"), nullable=False),
        sa.Column("tipo", sa.String(10), nullable=False),
        sa.Column("plaza", sa.String(40), nullable=False),
        sa.Column("posicion", sa.String(10), nullable=True),
        sa.Column("precio", sa.Numeric(14, 2), nullable=False),
        sa.Column("moneda", sa.String(3), nullable=False),
        sa.Column("fuente", sa.String(120), nullable=False),
        sa.Column("es_ilustrativo", sa.Boolean(), nullable=False),
        sa.UniqueConstraint(
            "fecha",
            "grano_id",
            "tipo",
            "plaza",
            "posicion",
            name="uq_precios_fecha_grano_tipo_plaza_posicion",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint("tipo IN ('pizarra', 'futuro')", name="ck_precios_tipo"),
        sa.CheckConstraint("moneda IN ('ARS', 'USD')", name="ck_precios_moneda"),
        sa.CheckConstraint(
            "(tipo = 'pizarra' AND posicion IS NULL) OR (tipo = 'futuro' AND posicion IS NOT NULL)",
            name="ck_precios_posicion_segun_tipo",
        ),
    )

    op.create_table(
        "productores",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("razon_social", sa.String(120), nullable=False),
        sa.Column("cuit", sa.String(13), nullable=False, unique=True),
        sa.Column("localidad", sa.String(80), nullable=False),
        sa.Column("provincia", sa.String(60), nullable=False),
    )

    op.create_table(
        "operaciones",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "productor_id", UUID(as_uuid=True), sa.ForeignKey("productores.id"), nullable=False
        ),
        sa.Column("grano_id", sa.Integer(), sa.ForeignKey("granos.id"), nullable=False),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("toneladas", sa.Numeric(12, 2), nullable=False),
        sa.Column("precio", sa.Numeric(14, 2), nullable=True),
        sa.Column("moneda", sa.String(3), nullable=False),
        sa.Column("fecha_operacion", sa.Date(), nullable=False),
        sa.Column("fecha_entrega_desde", sa.Date(), nullable=False),
        sa.Column("fecha_entrega_hasta", sa.Date(), nullable=False),
        sa.Column("estado", sa.String(12), nullable=False),
        sa.Column("origen", sa.String(12), nullable=False),
        sa.Column("extraccion_id", UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "tipo IN ('venta_disponible', 'venta_forward', 'a_fijar')", name="ck_operaciones_tipo"
        ),
        sa.CheckConstraint("moneda IN ('ARS', 'USD')", name="ck_operaciones_moneda"),
        sa.CheckConstraint(
            "estado IN ('confirmada', 'entregada', 'anulada')", name="ck_operaciones_estado"
        ),
        sa.CheckConstraint("origen IN ('manual', 'extraccion')", name="ck_operaciones_origen"),
    )
    op.create_index("ix_operaciones_productor_id", "operaciones", ["productor_id"])

    op.create_table(
        "estimaciones_agricolas",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("cultivo", sa.String(40), nullable=False),
        sa.Column("campania", sa.String(9), nullable=False),
        sa.Column("provincia", sa.String(60), nullable=False),
        sa.Column("provincia_id", sa.String(2), nullable=False),
        sa.Column("departamento", sa.String(80), nullable=False),
        sa.Column("departamento_id", sa.String(5), nullable=False),
        sa.Column("superficie_sembrada_ha", sa.Numeric(14, 2), nullable=True),
        sa.Column("superficie_cosechada_ha", sa.Numeric(14, 2), nullable=True),
        sa.Column("produccion_tm", sa.Numeric(16, 2), nullable=True),
        sa.Column("rendimiento_kgxha", sa.Numeric(10, 2), nullable=True),
        sa.UniqueConstraint(
            "cultivo",
            "campania",
            "provincia_id",
            "departamento_id",
            name="uq_estimaciones_cultivo_campania_depto",
        ),
    )

    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("feature", sa.String(12), nullable=False),
        sa.Column("operation", sa.String(30), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("error_type", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "feature IN ('brief', 'agent', 'extraction', 'rag')", name="ck_llm_calls_feature"
        ),
    )

    op.execute(V_POSICION_PRODUCTOR)
    op.execute(V_ULTIMO_PRECIO)
    op.execute(V_VARIACION_DIARIA)
    for view, comment in VIEW_COMMENTS.items():
        # Utility statements take no bind parameters; the comments are constants above.
        escaped = comment.replace("'", "''")
        op.execute(f"COMMENT ON VIEW {view} IS '{escaped}'")


def downgrade() -> None:
    for view in ("v_variacion_diaria", "v_ultimo_precio", "v_posicion_productor"):
        op.execute(f"DROP VIEW IF EXISTS {view}")
    op.drop_table("llm_calls")
    op.drop_table("estimaciones_agricolas")
    op.drop_index("ix_operaciones_productor_id", table_name="operaciones")
    op.drop_table("operaciones")
    op.drop_table("productores")
    op.drop_table("precios")
    op.drop_table("granos")
    # The vector extension is left installed: other objects may depend on it.
