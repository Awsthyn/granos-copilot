"""ORM models. The schema itself is owned by Alembic (alembic/versions); keep both in sync.

Table and column names are Spanish domain terms on purpose: they mirror the business
vocabulary of the discovery docs (granos, precios, productores, operaciones).

Value-level business rules (price > 0, tons > 0, delivery window order, fixed-price sales
carry a price, plausible price ranges) are NOT database constraints: ingestion validates them
and `python -m app.ingest check` audits what is stored (see ADR-006). The database enforces
identity, references and closed vocabularies.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.llm.base import EMBEDDING_DIMENSIONS

GRANOS = ("soja", "maiz", "trigo", "girasol")
TIPOS_PRECIO = ("pizarra", "futuro")
MONEDAS = ("ARS", "USD")
TIPOS_OPERACION = ("venta_disponible", "venta_forward", "a_fijar")
ESTADOS_OPERACION = ("confirmada", "entregada", "anulada")
ORIGENES_OPERACION = ("manual", "extraccion")
LLM_FEATURES = ("brief", "agent", "extraction", "rag")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


class Base(DeclarativeBase):
    pass


class Grano(Base):
    __tablename__ = "granos"
    __table_args__ = (CheckConstraint(_in("codigo", GRANOS), name="ck_granos_codigo"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(String(10), unique=True)
    nombre: Mapped[str] = mapped_column(String(40))


class Precio(Base):
    __tablename__ = "precios"
    __table_args__ = (
        # NULLS NOT DISTINCT: pizarra rows (posicion NULL) are unique per day, grain and plaza.
        UniqueConstraint(
            "fecha",
            "grano_id",
            "tipo",
            "plaza",
            "posicion",
            name="uq_precios_fecha_grano_tipo_plaza_posicion",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(_in("tipo", TIPOS_PRECIO), name="ck_precios_tipo"),
        CheckConstraint(_in("moneda", MONEDAS), name="ck_precios_moneda"),
        CheckConstraint(
            "(tipo = 'pizarra' AND posicion IS NULL) OR (tipo = 'futuro' AND posicion IS NOT NULL)",
            name="ck_precios_posicion_segun_tipo",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fecha: Mapped[date] = mapped_column(Date)
    grano_id: Mapped[int] = mapped_column(ForeignKey("granos.id"))
    tipo: Mapped[str] = mapped_column(String(10))
    plaza: Mapped[str] = mapped_column(String(40))
    posicion: Mapped[str | None] = mapped_column(String(10))
    precio: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    moneda: Mapped[str] = mapped_column(String(3))
    fuente: Mapped[str] = mapped_column(String(120))
    es_ilustrativo: Mapped[bool] = mapped_column(Boolean)


class Productor(Base):
    __tablename__ = "productores"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    razon_social: Mapped[str] = mapped_column(String(120))
    cuit: Mapped[str] = mapped_column(String(13), unique=True)
    localidad: Mapped[str] = mapped_column(String(80))
    provincia: Mapped[str] = mapped_column(String(60))


class Operacion(Base):
    __tablename__ = "operaciones"
    __table_args__ = (
        CheckConstraint(_in("tipo", TIPOS_OPERACION), name="ck_operaciones_tipo"),
        CheckConstraint(_in("moneda", MONEDAS), name="ck_operaciones_moneda"),
        CheckConstraint(_in("estado", ESTADOS_OPERACION), name="ck_operaciones_estado"),
        CheckConstraint(_in("origen", ORIGENES_OPERACION), name="ck_operaciones_origen"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    productor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("productores.id"), index=True)
    grano_id: Mapped[int] = mapped_column(ForeignKey("granos.id"))
    tipo: Mapped[str] = mapped_column(String(20))
    toneladas: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    precio: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    moneda: Mapped[str] = mapped_column(String(3))
    fecha_operacion: Mapped[date] = mapped_column(Date)
    fecha_entrega_desde: Mapped[date] = mapped_column(Date)
    fecha_entrega_hasta: Mapped[date] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(String(12))
    origen: Mapped[str] = mapped_column(String(12))
    # The P3 extraction that produced the row (extracciones.operacion_id points back; no FK
    # here to avoid a cycle between the two tables).
    extraccion_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class EstimacionAgricola(Base):
    __tablename__ = "estimaciones_agricolas"
    __table_args__ = (
        UniqueConstraint(
            "cultivo",
            "campania",
            "provincia_id",
            "departamento_id",
            name="uq_estimaciones_cultivo_campania_depto",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cultivo: Mapped[str] = mapped_column(String(40))
    campania: Mapped[str] = mapped_column(String(9))
    provincia: Mapped[str] = mapped_column(String(60))
    provincia_id: Mapped[str] = mapped_column(String(2))
    departamento: Mapped[str] = mapped_column(String(80))
    departamento_id: Mapped[str] = mapped_column(String(5))
    superficie_sembrada_ha: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    superficie_cosechada_ha: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    produccion_tm: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    rendimiento_kgxha: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class LLMCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (CheckConstraint(_in("feature", LLM_FEATURES), name="ck_llm_calls_feature"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    feature: Mapped[str] = mapped_column(String(12))
    operation: Mapped[str] = mapped_column(String(30))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)
    error_type: Mapped[str | None] = mapped_column(Text)


class Brief(Base):
    """A generated daily market report (P1). Several rows per day only with `force=true`."""

    __tablename__ = "briefs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    brief_date: Mapped[date] = mapped_column(Date, index=True)
    snapshot_date: Mapped[date] = mapped_column(Date)
    titulo: Mapped[str] = mapped_column(Text)
    bullets: Mapped[list[str]] = mapped_column(JSONB)
    cierre: Mapped[str] = mapped_column(Text)
    cifras_usadas: Mapped[list[str]] = mapped_column(JSONB)
    texto: Mapped[str] = mapped_column(Text)
    texto_telegram: Mapped[str] = mapped_column(Text)
    fallback: Mapped[bool] = mapped_column(Boolean)
    fallback_reason: Mapped[str | None] = mapped_column(Text)
    stale: Mapped[bool] = mapped_column(Boolean)
    llm_attempts: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))


class Documento(Base):
    """A public regulation PDF ingested for RAG (metadata from data/normas/FUENTES.md)."""

    __tablename__ = "documentos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    archivo: Mapped[str] = mapped_column(String(200), unique=True)
    titulo: Mapped[str] = mapped_column(String(200))
    cita: Mapped[str] = mapped_column(String(80))
    organismo: Mapped[str] = mapped_column(String(120))
    url_fuente: Mapped[str] = mapped_column(String(300))
    version: Mapped[str] = mapped_column(Text)
    fecha_descarga: Mapped[date] = mapped_column(Date)
    granos: Mapped[list[str]] = mapped_column(ARRAY(String(10)), server_default=text("'{}'"))
    sha256: Mapped[str] = mapped_column(String(64))


class Chunk(Base):
    """A section-aligned piece of a document, with its pages and embedding."""

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("documento_id", "orden", name="uq_chunks_documento_orden"),
        CheckConstraint("pagina_desde <= pagina_hasta", name="ck_chunks_paginas"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id", ondelete="CASCADE"))
    orden: Mapped[int] = mapped_column(Integer)
    seccion: Mapped[str] = mapped_column(String(80))
    pagina_desde: Mapped[int] = mapped_column(Integer)
    pagina_hasta: Mapped[int] = mapped_column(Integer)
    texto: Mapped[str] = mapped_column(Text)
    es_tabla: Mapped[bool] = mapped_column(Boolean, server_default=false())
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


AGENT_RUN_ESTADOS = ("en_curso", "ok", "max_pasos", "no_verificada", "error")


class AgentRun(Base):
    """One question to the P2 agent: what it answered, how, and what was removed."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(_in("estado", AGENT_RUN_ESTADOS), name="ck_agent_runs_estado"),
        Index("ix_agent_runs_cache", "cache_key", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pregunta: Mapped[str] = mapped_column(Text)
    cache_key: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    estado: Mapped[str] = mapped_column(String(20))
    pasos: Mapped[int] = mapped_column(Integer, server_default="0")
    respuesta: Mapped[str | None] = mapped_column(Text)
    fuentes: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    cifras_quitadas: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    reintentos: Mapped[int] = mapped_column(Integer, server_default="0")
    # Drafts the answer check rejected: [{"etapa", "texto", "motivos"}]. Never shown to users.
    borradores_descartados: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_type: Mapped[str | None] = mapped_column(Text)


class AgentStep(Base):
    """One tool execution inside a run."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paso: Mapped[int] = mapped_column(Integer)
    tool: Mapped[str] = mapped_column(String(40))
    argumentos: Mapped[dict[str, Any]] = mapped_column(JSONB)
    resumen: Mapped[str] = mapped_column(Text)
    ok: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int] = mapped_column(Integer)


class AgentRateLimit(Base):
    __tablename__ = "agent_rate_limits"
    __table_args__ = (
        PrimaryKeyConstraint("client_key", "window_start", name="pk_agent_rate_limits"),
    )

    client_key: Mapped[str] = mapped_column(String(64))
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hits: Mapped[int] = mapped_column(Integer)


ORIGENES_EXTRACCION = ("pdf", "mail")
ESTADOS_EXTRACCION = ("pendiente_revision", "aprobada", "rechazada")


class Extraccion(Base):
    """One P3 document: its text, what the model extracted, and the human review."""

    __tablename__ = "extracciones"
    __table_args__ = (
        CheckConstraint(_in("origen", ORIGENES_EXTRACCION), name="ck_extracciones_origen"),
        CheckConstraint(_in("estado", ESTADOS_EXTRACCION), name="ck_extracciones_estado"),
        Index("ix_extracciones_estado", "estado", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    origen: Mapped[str] = mapped_column(String(4))
    archivo_nombre: Mapped[str | None] = mapped_column(String(200))
    texto_fuente: Mapped[str] = mapped_column(Text)
    resultado_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    estado: Mapped[str] = mapped_column(String(20))
    revisado_por: Mapped[str | None] = mapped_column(String(120))
    revisado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_rechazo: Mapped[str | None] = mapped_column(Text)
    operacion_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operaciones.id"))
    prompt_version: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))


class ExtraccionCorreccion(Base):
    """Extracted vs. approved value of one field: equal values count as a correct field."""

    __tablename__ = "extraccion_correcciones"
    __table_args__ = (
        UniqueConstraint("extraccion_id", "campo", name="uq_extraccion_correcciones_campo"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    extraccion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("extracciones.id", ondelete="CASCADE")
    )
    campo: Mapped[str] = mapped_column(String(30))
    valor_extraido: Mapped[str | None] = mapped_column(Text)
    valor_final: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


FEEDBACK_VALORES = ("positivo", "negativo")


class AgentFeedback(Base):
    """A user's opinion of one agent answer (thumbs up/down and an optional comment)."""

    __tablename__ = "agent_feedback"
    __table_args__ = (
        CheckConstraint(_in("valor", FEEDBACK_VALORES), name="ck_agent_feedback_valor"),
    )

    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), primary_key=True
    )
    valor: Mapped[str] = mapped_column(String(10))
    comentario: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtraccionArchivo(Base):
    """The uploaded PDF, kept only while its extraction waits for review (ADR-013)."""

    __tablename__ = "extraccion_archivos"

    extraccion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("extracciones.id", ondelete="CASCADE"), primary_key=True
    )
    contenido: Mapped[bytes] = mapped_column(LargeBinary)
    content_type: Mapped[str] = mapped_column(String(40))
