"""Idempotent upserts for the ingestion commands. All writes go through here."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Boolean, Table, delete, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EstimacionAgricola, Grano, Operacion, Precio, Productor
from app.ingest.demo import OperacionDemo, ProductorDemo
from app.ingest.estimaciones import EstimacionRow
from app.ingest.precios import PrecioKey, PrecioRow

# asyncpg allows 32767 bind parameters per statement; stay well below it.
_MAX_PARAMS = 30000


@dataclass(frozen=True, slots=True)
class UpsertResult:
    inserted: int = 0
    updated: int = 0

    def __add__(self, other: "UpsertResult") -> "UpsertResult":
        return UpsertResult(self.inserted + other.inserted, self.updated + other.updated)


def _batches(rows: Sequence[dict[str, Any]], width: int) -> Iterable[Sequence[dict[str, Any]]]:
    size = max(1, _MAX_PARAMS // max(1, width))
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


async def _upsert(
    session: AsyncSession,
    table: Table,
    rows: Sequence[dict[str, Any]],
    *,
    constraint: str | None = None,
    index_elements: Sequence[str] | None = None,
) -> UpsertResult:
    """INSERT ... ON CONFLICT DO UPDATE, counting inserts vs updates (`xmax = 0` on insert)."""
    if not rows:
        return UpsertResult()
    total = UpsertResult()
    key_columns = set(index_elements or ())
    for batch in _batches(rows, len(rows[0])):
        statement = insert(table).values(list(batch))
        update_columns = {
            name: statement.excluded[name]
            for name in batch[0]
            if name != "id" and name not in key_columns
        }
        upsert = statement.on_conflict_do_update(
            constraint=constraint, index_elements=index_elements, set_=update_columns
        )
        inserted_flag = literal_column("(xmax = 0)", type_=Boolean).label("inserted")
        flags: Sequence[bool] = (await session.scalars(upsert.returning(inserted_flag))).all()
        inserted = sum(1 for flag in flags if flag)
        total = total + UpsertResult(inserted=inserted, updated=len(flags) - inserted)
    return total


async def grano_ids(session: AsyncSession) -> dict[str, int]:
    result = await session.execute(select(Grano.codigo, Grano.id))
    return {codigo: grano_id for codigo, grano_id in result}


async def upsert_precios(session: AsyncSession, rows: Iterable[PrecioRow]) -> UpsertResult:
    ids = await grano_ids(session)
    unique = {row.key: row for row in rows}  # one statement cannot touch a key twice
    values = [
        {
            "fecha": row.fecha,
            "grano_id": ids[row.grano],
            "tipo": row.tipo,
            "plaza": row.plaza,
            "posicion": row.posicion,
            "precio": row.precio,
            "moneda": row.moneda,
            "fuente": row.fuente,
            "es_ilustrativo": row.es_ilustrativo,
        }
        for row in unique.values()
    ]
    return await _upsert(
        session,
        Precio.__table__,  # pyright: ignore[reportArgumentType]
        values,
        constraint="uq_precios_fecha_grano_tipo_plaza_posicion",
    )


async def delete_precios(session: AsyncSession, keys: Iterable[PrecioKey]) -> int:
    """Delete prices by natural key (posicion NULL matches pizarra rows); returns rows deleted."""
    ids = await grano_ids(session)
    deleted = 0
    for fecha, grano, tipo, plaza, posicion in keys:
        statement = delete(Precio).where(
            Precio.fecha == fecha,
            Precio.grano_id == ids[grano],
            Precio.tipo == tipo,
            Precio.plaza == plaza,
            Precio.posicion.is_not_distinct_from(posicion),
        )
        removed = await session.scalars(statement.returning(Precio.id))
        deleted += len(removed.all())
    return deleted


async def upsert_estimaciones(session: AsyncSession, rows: Iterable[EstimacionRow]) -> UpsertResult:
    unique = {row.key: row for row in rows}
    values = [row.model_dump() for row in unique.values()]
    return await _upsert(
        session,
        EstimacionAgricola.__table__,  # pyright: ignore[reportArgumentType]
        values,
        constraint="uq_estimaciones_cultivo_campania_depto",
    )


async def upsert_productores(
    session: AsyncSession, productores: Iterable[ProductorDemo]
) -> UpsertResult:
    values = [
        {
            "id": p.id,
            "razon_social": p.razon_social,
            "cuit": p.cuit,
            "localidad": p.localidad,
            "provincia": p.provincia,
        }
        for p in productores
    ]
    return await _upsert(
        session,
        Productor.__table__,  # pyright: ignore[reportArgumentType]
        values,
        index_elements=["id"],
    )


async def upsert_operaciones(
    session: AsyncSession, operaciones: Iterable[OperacionDemo], origen: str = "manual"
) -> UpsertResult:
    ids = await grano_ids(session)
    values = [
        {
            "id": o.id,
            "productor_id": o.productor_id,
            "grano_id": ids[o.grano],
            "tipo": o.tipo,
            "toneladas": o.toneladas,
            "precio": o.precio,
            "moneda": o.moneda,
            "fecha_operacion": o.fecha_operacion,
            "fecha_entrega_desde": o.fecha_entrega_desde,
            "fecha_entrega_hasta": o.fecha_entrega_hasta,
            "estado": o.estado,
            "origen": origen,
            "extraccion_id": None,
        }
        for o in operaciones
    ]
    return await _upsert(
        session,
        Operacion.__table__,  # pyright: ignore[reportArgumentType]
        values,
        index_elements=["id"],
    )
