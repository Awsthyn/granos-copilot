"""DB access for P3 extractions, their review and the operations they create."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Extraccion,
    ExtraccionArchivo,
    ExtraccionCorreccion,
    Grano,
    Operacion,
    Productor,
)


async def insert_extraccion(
    session: AsyncSession,
    *,
    origen: str,
    archivo_nombre: str | None,
    texto_fuente: str,
    resultado_json: dict[str, Any],
    prompt_version: str,
    provider: str,
    model: str,
) -> Extraccion:
    row = Extraccion(
        id=uuid.uuid4(),
        origen=origen,
        archivo_nombre=archivo_nombre,
        texto_fuente=texto_fuente,
        resultado_json=resultado_json,
        estado="pendiente_revision",  # the only state an extraction is created in
        prompt_version=prompt_version,
        provider=provider,
        model=model,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def get_extraccion(
    session: AsyncSession, extraccion_id: uuid.UUID, *, for_update: bool = False
) -> Extraccion | None:
    statement = select(Extraccion).where(Extraccion.id == extraccion_id)
    if for_update:
        statement = statement.with_for_update()
    return await session.scalar(statement)


async def list_extracciones(
    session: AsyncSession, estado: str | None, limit: int
) -> list[Extraccion]:
    statement = select(Extraccion).order_by(Extraccion.created_at.desc()).limit(limit)
    if estado is not None:
        statement = statement.where(Extraccion.estado == estado)
    return list(await session.scalars(statement))


async def productor_exists(session: AsyncSession, productor_id: uuid.UUID) -> bool:
    found = await session.scalar(select(Productor.id).where(Productor.id == productor_id))
    return found is not None


async def insert_operacion(
    session: AsyncSession,
    *,
    extraccion_id: uuid.UUID,
    productor_id: uuid.UUID,
    grano: str,
    tipo: str,
    toneladas: Decimal,
    precio: Decimal | None,
    moneda: str,
    fecha_operacion: date,
    fecha_entrega_desde: date,
    fecha_entrega_hasta: date,
) -> uuid.UUID:
    grano_id = await session.scalar(select(Grano.id).where(Grano.codigo == grano))
    if grano_id is None:
        raise ValueError(f"unknown grain {grano!r}")
    operacion = Operacion(
        id=uuid.uuid4(),
        productor_id=productor_id,
        grano_id=grano_id,
        tipo=tipo,
        toneladas=toneladas,
        precio=precio,
        moneda=moneda,
        fecha_operacion=fecha_operacion,
        fecha_entrega_desde=fecha_entrega_desde,
        fecha_entrega_hasta=fecha_entrega_hasta,
        estado="confirmada",
        origen="extraccion",
        extraccion_id=extraccion_id,
    )
    session.add(operacion)
    await session.flush()
    return operacion.id


async def insert_correcciones(
    session: AsyncSession,
    extraccion_id: uuid.UUID,
    valores: list[tuple[str, str | None, str | None]],
) -> None:
    session.add_all(
        ExtraccionCorreccion(
            extraccion_id=extraccion_id, campo=campo, valor_extraido=extraido, valor_final=final
        )
        for campo, extraido, final in valores
    )
    await session.flush()


# --- metrics -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FieldPrecision:
    campo: str
    revisados: int
    correctos: int


@dataclass(frozen=True, slots=True)
class ReviewTotals:
    pendientes: int
    aprobadas: int
    rechazadas: int
    segundos_medios: float | None


async def field_precision(session: AsyncSession) -> list[FieldPrecision]:
    """Per field: approved extractions and how many kept the extracted value unchanged.

    NULL == NULL counts as correct (the model said "not in the document" and it was not)."""
    correct = func.sum(
        case(
            (
                ExtraccionCorreccion.valor_extraido.is_not_distinct_from(
                    ExtraccionCorreccion.valor_final
                ),
                1,
            ),
            else_=0,
        )
    )
    statement = (
        select(ExtraccionCorreccion.campo, func.count(), correct)
        .group_by(ExtraccionCorreccion.campo)
        .order_by(ExtraccionCorreccion.campo)
    )
    return [
        FieldPrecision(campo, int(total), int(ok or 0))
        for campo, total, ok in await session.execute(statement)
    ]


async def review_totals(session: AsyncSession) -> ReviewTotals:
    counts = dict(
        (estado, int(n))
        for estado, n in await session.execute(
            select(Extraccion.estado, func.count()).group_by(Extraccion.estado)
        )
    )
    seconds = await session.scalar(
        select(
            func.avg(func.extract("epoch", Extraccion.revisado_at - Extraccion.created_at))
        ).where(Extraccion.revisado_at.is_not(None))
    )
    return ReviewTotals(
        pendientes=counts.get("pendiente_revision", 0),
        aprobadas=counts.get("aprobada", 0),
        rechazadas=counts.get("rechazada", 0),
        segundos_medios=None if seconds is None else float(seconds),
    )


# --- the PDF, kept only while pending (ADR-013) --------------------------------------------


async def insert_archivo(
    session: AsyncSession, extraccion_id: uuid.UUID, contenido: bytes, content_type: str
) -> None:
    session.add(
        ExtraccionArchivo(
            extraccion_id=extraccion_id, contenido=contenido, content_type=content_type
        )
    )
    await session.flush()


async def get_archivo(session: AsyncSession, extraccion_id: uuid.UUID) -> ExtraccionArchivo | None:
    return await session.get(ExtraccionArchivo, extraccion_id)


async def has_archivo(session: AsyncSession, extraccion_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(ExtraccionArchivo.extraccion_id).where(
            ExtraccionArchivo.extraccion_id == extraccion_id
        )
    )
    return found is not None


async def delete_archivo(session: AsyncSession, extraccion_id: uuid.UUID) -> None:
    await session.execute(
        delete(ExtraccionArchivo).where(ExtraccionArchivo.extraccion_id == extraccion_id)
    )
