"""Small, fictitious market snapshots for brief tests (values are illustrative)."""

from datetime import date
from decimal import Decimal

from app.services.market_snapshot import MarketSnapshot, PriceRow, build_snapshot

FRIDAY = date(2026, 12, 4)
THURSDAY = date(2026, 12, 3)
MONDAY_AFTER = date(2026, 12, 7)
WEDNESDAY_AFTER = date(2026, 12, 9)


def row(
    grano: str,
    tipo: str,
    precio: str,
    *,
    fecha: date = FRIDAY,
    posicion: str | None = None,
    anterior: str | None = None,
    pct: str | None = None,
    es_ilustrativo: bool = False,
) -> PriceRow:
    moneda = "ARS" if tipo == "pizarra" else "USD"
    precio_d = Decimal(precio)
    anterior_d = Decimal(anterior) if anterior else None
    return PriceRow(
        grano=grano,
        tipo=tipo,
        plaza="Rosario",
        posicion=posicion,
        fecha=fecha,
        precio=precio_d,
        moneda=moneda,
        fuente="granos.ar (Consiagro / CAC Rosario)" if tipo == "pizarra" else "A3 Mercados",
        es_ilustrativo=es_ilustrativo,
        fecha_anterior=THURSDAY if anterior_d is not None else None,
        precio_anterior=anterior_d,
        variacion_abs=precio_d - anterior_d if anterior_d is not None else None,
        variacion_pct=Decimal(pct) if pct else None,
    )


def standard_rows(*, es_ilustrativo: bool = False) -> list[PriceRow]:
    return [
        row(
            "soja",
            "pizarra",
            "575000",
            anterior="570000",
            pct="0.88",
            es_ilustrativo=es_ilustrativo,
        ),
        row("soja", "futuro", "358.0", posicion="DIC26", anterior="356.5", pct="0.42"),
        row("soja", "futuro", "359.0", posicion="ENE27", anterior="358.0", pct="0.28"),
        row("soja", "futuro", "344.0", posicion="MAY27"),
        row("maiz", "pizarra", "288000", anterior="282660", pct="1.89"),
        row("trigo", "pizarra", "318600", anterior="313170", pct="1.73"),
    ]


def standard_snapshot(
    as_of: date = MONDAY_AFTER, *, es_ilustrativo: bool = False
) -> MarketSnapshot:
    return build_snapshot(standard_rows(es_ilustrativo=es_ilustrativo), as_of)
