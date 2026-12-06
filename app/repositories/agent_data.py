"""Read-only queries behind the P2 agent's tools. All parameterized; none built from model text.

Callers pass a session from `read_only_session` (READ ONLY transaction, statement timeout).
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import String, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import EstimacionAgricola, Grano, Precio, Productor
from app.db.views import v_posicion_productor, v_ultimo_precio

# --- prices --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PriceRecord:
    grano: str
    tipo: str
    plaza: str
    posicion: str | None
    fecha: date
    precio: Decimal
    moneda: str
    fuente: str
    es_ilustrativo: bool


def _price_record(row: Any) -> PriceRecord:  # a Row of either price query
    return PriceRecord(
        grano=row.grano,
        tipo=row.tipo,
        plaza=row.plaza,
        posicion=row.posicion,
        fecha=row.fecha,
        precio=row.precio,
        moneda=row.moneda,
        fuente=row.fuente,
        es_ilustrativo=row.es_ilustrativo,
    )


async def latest_prices(
    session: AsyncSession, grano: str, tipo: str | None = None
) -> list[PriceRecord]:
    """Latest stored date of each price type for `grano`, every series of that date.

    Taking only the newest date per type drops expired futures positions, which keep their
    last settlement in v_ultimo_precio.
    """
    v = v_ultimo_precio
    newest = (
        select(v.c.tipo, func.max(v.c.fecha).label("fecha"))
        .where(v.c.grano == grano)
        .group_by(v.c.tipo)
        .subquery()
    )
    statement = (
        select(v)
        .join(newest, (newest.c.tipo == v.c.tipo) & (newest.c.fecha == v.c.fecha))
        .where(v.c.grano == grano)
        .order_by(v.c.tipo, v.c.plaza, v.c.posicion)
    )
    if tipo is not None:
        statement = statement.where(v.c.tipo == tipo)
    return [_price_record(row) for row in await session.execute(statement)]


async def prices_on(
    session: AsyncSession, grano: str, fecha: date, tipo: str | None = None
) -> list[PriceRecord]:
    statement = (
        select(
            Grano.codigo.label("grano"),
            Precio.tipo,
            Precio.plaza,
            Precio.posicion,
            Precio.fecha,
            Precio.precio,
            Precio.moneda,
            Precio.fuente,
            Precio.es_ilustrativo,
        )
        .join(Grano, Grano.id == Precio.grano_id)
        .where(Grano.codigo == grano, Precio.fecha == fecha)
        .order_by(Precio.tipo, Precio.plaza, Precio.posicion)
    )
    if tipo is not None:
        statement = statement.where(Precio.tipo == tipo)
    return [_price_record(row) for row in await session.execute(statement)]


async def previous_price_date(
    session: AsyncSession, grano: str, fecha: date, tipo: str | None = None
) -> date | None:
    """Most recent date before `fecha` with a stored price (for 'no data that day')."""
    statement = (
        select(func.max(Precio.fecha))
        .join(Grano, Grano.id == Precio.grano_id)
        .where(Grano.codigo == grano, Precio.fecha < fecha)
    )
    if tipo is not None:
        statement = statement.where(Precio.tipo == tipo)
    return await session.scalar(statement)


# --- producers and positions ---------------------------------------------------------------

# Minimum trigram similarity for a fuzzy candidate (pg_trgm's own default is 0.3).
SIMILARITY_FLOOR = 0.3
MAX_CANDIDATES = 8

Match = Literal["exacta", "contiene", "similar"]


@dataclass(frozen=True, slots=True)
class ProductorCandidate:
    id: uuid.UUID
    razon_social: str
    localidad: str
    provincia: str
    match: Match


def _folded(column: ColumnElement[str] | InstrumentedAttribute[str]) -> ColumnElement[str]:
    return func.lower(func.unaccent(column))


async def find_productores(session: AsyncSession, nombre: str) -> list[ProductorCandidate]:
    """Producers whose name equals, contains or resembles `nombre` (case and accents ignored).

    Each candidate says how it matched; choosing among them is the caller's job.
    """
    term = func.lower(func.unaccent(literal(nombre.strip(), String)))
    name = _folded(Productor.razon_social)
    similarity = func.similarity(name, term)
    match_kind = case(
        (name == term, literal("exacta")),
        (func.strpos(name, term) > 0, literal("contiene")),
        else_=literal("similar"),
    )
    statement = (
        select(
            Productor.id,
            Productor.razon_social,
            Productor.localidad,
            Productor.provincia,
            match_kind.label("match"),
        )
        .where(or_(func.strpos(name, term) > 0, similarity >= SIMILARITY_FLOOR))
        .order_by(similarity.desc(), Productor.razon_social)
        .limit(MAX_CANDIDATES)
    )
    return [
        ProductorCandidate(row.id, row.razon_social, row.localidad, row.provincia, row.match)
        for row in await session.execute(statement)
    ]


@dataclass(frozen=True, slots=True)
class PositionRecord:
    grano: str
    tipo: str
    operaciones: int
    toneladas_vendidas: Decimal
    toneladas_entregadas: Decimal
    toneladas_pendientes: Decimal


async def position(
    session: AsyncSession, productor_id: uuid.UUID, grano: str | None = None
) -> list[PositionRecord]:
    v = v_posicion_productor
    statement = select(v).where(v.c.productor_id == productor_id).order_by(v.c.grano, v.c.tipo)
    if grano is not None:
        statement = statement.where(v.c.grano == grano)
    return [
        PositionRecord(
            grano=row.grano,
            tipo=row.tipo,
            operaciones=row.operaciones,
            toneladas_vendidas=row.toneladas_vendidas,
            toneladas_entregadas=row.toneladas_entregadas,
            toneladas_pendientes=row.toneladas_pendientes,
        )
        for row in await session.execute(statement)
    ]


# --- crop estimates ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CampaignRecord:
    cultivo: str
    campania: str
    provincia: str | None  # None = national total
    departamentos: int
    superficie_sembrada_ha: Decimal | None
    superficie_cosechada_ha: Decimal | None
    produccion_tm: Decimal | None
    rendimiento_kgxha: Decimal | None


async def latest_campaign(session: AsyncSession, cultivo: str) -> str | None:
    return await session.scalar(
        select(func.max(EstimacionAgricola.campania)).where(EstimacionAgricola.cultivo == cultivo)
    )


async def matching_provinces(session: AsyncSession, cultivo: str, provincia: str) -> list[str]:
    name = _folded(EstimacionAgricola.provincia)
    term = func.lower(func.unaccent(literal(provincia.strip(), String)))
    statement = (
        select(EstimacionAgricola.provincia)
        .where(EstimacionAgricola.cultivo == cultivo)
        .where(or_(name == term, func.strpos(name, term) > 0))
        .distinct()
        .order_by(EstimacionAgricola.provincia)
    )
    return list(await session.scalars(statement))


async def campaign_totals(
    session: AsyncSession, cultivo: str, campania: str, provincia: str | None = None
) -> CampaignRecord | None:
    """Sums over departments. Yield = production / harvested area, over departments that
    report both (a department missing one of them would skew it)."""
    e = EstimacionAgricola
    both = (e.produccion_tm.is_not(None)) & (e.superficie_cosechada_ha.is_not(None))
    produccion_con_area = func.sum(e.produccion_tm).filter(both)
    area_con_produccion = func.sum(e.superficie_cosechada_ha).filter(both)
    statement = select(
        func.count().label("departamentos"),
        func.sum(e.superficie_sembrada_ha).label("sembrada"),
        func.sum(e.superficie_cosechada_ha).label("cosechada"),
        func.sum(e.produccion_tm).label("produccion"),
        func.round(produccion_con_area * 1000 / func.nullif(area_con_produccion, 0), 0).label(
            "rendimiento"
        ),
    ).where(e.cultivo == cultivo, e.campania == campania)
    if provincia is not None:
        statement = statement.where(e.provincia == provincia)
    row = (await session.execute(statement)).one()
    if row.departamentos == 0:
        return None
    return CampaignRecord(
        cultivo=cultivo,
        campania=campania,
        provincia=provincia,
        departamentos=row.departamentos,
        superficie_sembrada_ha=row.sembrada,
        superficie_cosechada_ha=row.cosechada,
        produccion_tm=row.produccion,
        rendimiento_kgxha=row.rendimiento,
    )
