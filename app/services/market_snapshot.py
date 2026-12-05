"""Market snapshot for the daily brief: latest prices per grain, built from the SQL views.

No LLM here. The snapshot is the only source of numbers the brief may use.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel

GRAIN_ORDER = ("soja", "maiz", "trigo", "girasol")
GRAIN_NAMES = {"soja": "Soja", "maiz": "Maíz", "trigo": "Trigo", "girasol": "Girasol"}
FUTURES_POSITIONS = 2
# Brief data older than this many business days is reported as stale.
MAX_BUSINESS_DAYS_OLD = 1

_MONTHS = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")


def business_days_between(start: date, end: date) -> int:
    """Weekdays in (start, end]. No holiday calendar yet (see ADR-006): holidays count."""
    if end <= start:
        return 0
    return sum(1 for k in range(1, (end - start).days + 1) if (start + timedelta(k)).weekday() < 5)


def position_month(posicion: str) -> date | None:
    """`MAY27` -> 2027-05-01; None for labels that are not a delivery month (e.g. DISPO)."""
    if len(posicion) != 5 or posicion[:3] not in _MONTHS or not posicion[3:].isdigit():
        return None
    return date(2000 + int(posicion[3:]), _MONTHS.index(posicion[:3]) + 1, 1)


@dataclass(frozen=True, slots=True)
class PriceRow:
    """One row of v_ultimo_precio joined with its v_variacion_diaria change."""

    grano: str
    tipo: str
    plaza: str
    posicion: str | None
    fecha: date
    precio: Decimal
    moneda: str
    fuente: str
    es_ilustrativo: bool
    fecha_anterior: date | None
    precio_anterior: Decimal | None
    variacion_abs: Decimal | None
    variacion_pct: Decimal | None


class PricePoint(BaseModel):
    tipo: str
    plaza: str
    posicion: str | None
    fecha: date
    precio: Decimal
    moneda: str
    fuente: str
    es_ilustrativo: bool
    fecha_anterior: date | None
    precio_anterior: Decimal | None
    variacion_abs: Decimal | None
    variacion_pct: Decimal | None


class GrainSnapshot(BaseModel):
    grano: str
    nombre: str
    pizarra: PricePoint | None
    futuros: list[PricePoint]

    def points(self) -> list[PricePoint]:
        return ([self.pizarra] if self.pizarra else []) + self.futuros


class MarketSnapshot(BaseModel):
    as_of: date
    snapshot_date: date
    business_days_old: int
    granos: list[GrainSnapshot]

    @property
    def stale(self) -> bool:
        return self.business_days_old > MAX_BUSINESS_DAYS_OLD

    def points(self) -> list[PricePoint]:
        return [point for grain in self.granos for point in grain.points()]

    @property
    def any_illustrative(self) -> bool:
        return any(point.es_ilustrativo for point in self.points())


class NoMarketDataError(LookupError):
    """There are no prices to build a brief from."""


def _point(row: PriceRow) -> PricePoint:
    return PricePoint(
        tipo=row.tipo,
        plaza=row.plaza,
        posicion=row.posicion,
        fecha=row.fecha,
        precio=row.precio,
        moneda=row.moneda,
        fuente=row.fuente,
        es_ilustrativo=row.es_ilustrativo,
        fecha_anterior=row.fecha_anterior,
        precio_anterior=row.precio_anterior,
        variacion_abs=row.variacion_abs,
        variacion_pct=row.variacion_pct,
    )


def _nearest_futures(rows: Sequence[PriceRow]) -> list[PricePoint]:
    """The FUTURES_POSITIONS nearest delivery months among positions still quoted.

    A position is "still quoted" when it has a settlement on the grain's latest futures date;
    expired positions keep their last settlement in v_ultimo_precio and are left out. DISPO
    (spot delivery) is not a delivery month and is left out too.
    """
    monthly = [(position_month(r.posicion or ""), r) for r in rows]
    dated = [(month, r) for month, r in monthly if month is not None]
    if not dated:
        return []
    latest = max(r.fecha for _, r in dated)
    active = sorted(
        ((month, r) for month, r in dated if r.fecha == latest), key=lambda pair: pair[0]
    )
    return [_point(r) for _, r in active[:FUTURES_POSITIONS]]


def build_snapshot(rows: Sequence[PriceRow], as_of: date) -> MarketSnapshot:
    """Assemble the snapshot from the latest price rows; raises NoMarketDataError if empty."""
    granos: list[GrainSnapshot] = []
    for grano in GRAIN_ORDER:
        grain_rows = [r for r in rows if r.grano == grano]
        pizarras = sorted(
            (r for r in grain_rows if r.tipo == "pizarra"), key=lambda r: r.fecha, reverse=True
        )
        futuros = _nearest_futures([r for r in grain_rows if r.tipo == "futuro"])
        pizarra = _point(pizarras[0]) if pizarras else None
        if pizarra is None and not futuros:
            continue
        granos.append(
            GrainSnapshot(grano=grano, nombre=GRAIN_NAMES[grano], pizarra=pizarra, futuros=futuros)
        )
    if not granos:
        raise NoMarketDataError("no prices loaded")
    newest = max(point.fecha for grain in granos for point in grain.points())
    return MarketSnapshot(
        as_of=as_of,
        snapshot_date=newest,
        business_days_old=business_days_between(newest, as_of),
        granos=granos,
    )
