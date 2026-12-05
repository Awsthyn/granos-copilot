"""Raw-SQL helpers to plant rows, bypassing ingestion validation on purpose (bad data included)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def add_precio(
    session: AsyncSession,
    *,
    fecha: date,
    precio: Decimal | float | int,
    grano: str = "soja",
    tipo: str = "pizarra",
    plaza: str = "Rosario",
    posicion: str | None = None,
    moneda: str = "ARS",
    es_ilustrativo: bool = True,
) -> None:
    await session.execute(
        text("""
            INSERT INTO precios (fecha, grano_id, tipo, plaza, posicion, precio, moneda, fuente,
                                 es_ilustrativo)
            SELECT :fecha, g.id, :tipo, :plaza, :posicion, :precio, :moneda, 'test (ficticio)',
                   :es_ilustrativo
            FROM granos g WHERE g.codigo = :grano
        """),
        {
            "fecha": fecha,
            "precio": Decimal(str(precio)),
            "grano": grano,
            "tipo": tipo,
            "plaza": plaza,
            "posicion": posicion,
            "moneda": moneda,
            "es_ilustrativo": es_ilustrativo,
        },
    )


async def add_productor(session: AsyncSession, razon_social: str = "Test Demo S.A.") -> uuid.UUID:
    productor_id = uuid.uuid4()
    await session.execute(
        text("""
            INSERT INTO productores (id, razon_social, cuit, localidad, provincia)
            VALUES (:id, :razon_social, :cuit, 'Firmat', 'Santa Fe')
        """),
        {
            "id": productor_id,
            "razon_social": razon_social,
            "cuit": f"99-{productor_id.int % 10**8:08d}-0",
        },
    )
    return productor_id


async def add_operacion(
    session: AsyncSession,
    productor_id: uuid.UUID,
    *,
    grano: str = "soja",
    tipo: str = "venta_disponible",
    toneladas: Decimal | int = 300,
    precio: Decimal | float | None = 350,
    moneda: str = "USD",
    fecha_operacion: date = date(2026, 11, 2),
    fecha_entrega_desde: date = date(2026, 11, 2),
    fecha_entrega_hasta: date = date(2026, 11, 30),
    estado: str = "confirmada",
) -> uuid.UUID:
    operacion_id = uuid.uuid4()
    await session.execute(
        text("""
            INSERT INTO operaciones (id, productor_id, grano_id, tipo, toneladas, precio, moneda,
                                     fecha_operacion, fecha_entrega_desde, fecha_entrega_hasta,
                                     estado, origen)
            SELECT :id, :productor_id, g.id, :tipo, :toneladas, :precio, :moneda,
                   :fecha_operacion, :fecha_entrega_desde, :fecha_entrega_hasta, :estado, 'manual'
            FROM granos g WHERE g.codigo = :grano
        """),
        {
            "id": operacion_id,
            "productor_id": productor_id,
            "grano": grano,
            "tipo": tipo,
            "toneladas": Decimal(str(toneladas)),
            "precio": None if precio is None else Decimal(str(precio)),
            "moneda": moneda,
            "fecha_operacion": fecha_operacion,
            "fecha_entrega_desde": fecha_entrega_desde,
            "fecha_entrega_hasta": fecha_entrega_hasta,
            "estado": estado,
        },
    )
    return operacion_id
