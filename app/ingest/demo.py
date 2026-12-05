"""Fictitious producers and sales for the demo (ILLUSTRATIVE DATA, not real).

Deterministic: the same seed always produces the same rows (stable UUIDs included), so
loading twice upserts the same records. Dates are anchored to a fixed day, not to "today".

Every quantity below is a scenario assumption ("supuesto del escenario") for an inland
brokerage, except the reference prices, which cite their public source.
"""

import math
import random
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.ingest.cuit import fictitious_cuit

DEFAULT_SEED = 20261205
ANCHOR_DATE = date(2026, 12, 4)
N_PRODUCTORES = 40
N_OPERACIONES = 400
_NAMESPACE = uuid.UUID("6f1d3c2a-9b7e-4c55-8a10-2f6b5e4d3c21")

# Reference prices: Rosario pizarra of 2026-12-03 published by granos.ar (Consiagro / BCR
# Rosario), ARS/t and USD/t (BNA divisas 1612). Demo prices are drawn around them.
REF_ARS = {
    "soja": Decimal(575000),
    "maiz": Decimal(288000),
    "trigo": Decimal(318600),
    "girasol": Decimal(716000),
}
REF_USD = {
    "soja": Decimal("356.70"),
    "maiz": Decimal("178.66"),
    "trigo": Decimal("197.64"),
    "girasol": Decimal("444.17"),
}

# Supuestos del escenario: grain mix and operation mix of an inland brokerage.
GRANO_PESOS = {"soja": 45, "maiz": 35, "trigo": 15, "girasol": 5}
TIPO_PESOS = {"venta_disponible": 50, "venta_forward": 30, "a_fijar": 20}
TONELADAS_POR_CAMION = 30  # supuesto del escenario: a semi-trailer carries ~28-30 t

# Supuesto del escenario: delivery windows for forward sales (harvest months), as
# (month_from, day_from, month_to, day_to); trigo's window crosses the year.
VENTANAS_COSECHA = {
    "soja": (4, 15, 6, 30),
    "maiz": (3, 15, 7, 31),
    "trigo": (12, 1, 1, 31),
    "girasol": (1, 15, 3, 31),
}

# Real inland localities (public geography); the companies placed there are invented.
LOCALIDADES = (
    ("Venado Tuerto", "Santa Fe"),
    ("Firmat", "Santa Fe"),
    ("Casilda", "Santa Fe"),
    ("Cañada de Gómez", "Santa Fe"),
    ("Rufino", "Santa Fe"),
    ("Marcos Juárez", "Córdoba"),
    ("Bell Ville", "Córdoba"),
    ("Laboulaye", "Córdoba"),
    ("Corral de Bustos", "Córdoba"),
    ("Pergamino", "Buenos Aires"),
    ("Rojas", "Buenos Aires"),
    ("Junín", "Buenos Aires"),
    ("Arrecifes", "Buenos Aires"),
    ("Colón", "Buenos Aires"),
)

# Invented names; every razón social carries "Demo" so no row can pass for a real company.
_NOMBRES = (
    "La Calandria",
    "El Hornero",
    "Los Talas",
    "La Tijereta",
    "El Benteveo",
    "Las Cortaderas",
    "El Ombú Viejo",
    "La Lechuza",
    "Los Cardales",
    "La Cañada Honda",
    "El Chimango",
    "Las Tres Lagunas",
    "La Paloma Torcaz",
    "El Tero Real",
    "Los Espinillos",
    "La Garza Mora",
    "El Carancho",
    "Las Acacias Negras",
    "La Vizcachera",
    "El Ñandú",
)
_SOCIEDADES = ("S.A.", "S.R.L.", "S.A.S.", "Hnos. S.H.")


@dataclass(frozen=True, slots=True)
class ProductorDemo:
    id: uuid.UUID
    razon_social: str
    cuit: str
    localidad: str
    provincia: str


@dataclass(frozen=True, slots=True)
class OperacionDemo:
    id: uuid.UUID
    productor_id: uuid.UUID
    grano: str
    tipo: str
    toneladas: Decimal
    precio: Decimal | None
    moneda: str
    fecha_operacion: date
    fecha_entrega_desde: date
    fecha_entrega_hasta: date
    estado: str

    @property
    def business_key(self) -> tuple[object, ...]:
        return (
            self.productor_id,
            self.grano,
            self.tipo,
            self.toneladas,
            self.precio,
            self.moneda,
            self.fecha_operacion,
            self.fecha_entrega_desde,
            self.fecha_entrega_hasta,
        )


@dataclass(frozen=True, slots=True)
class DemoDataset:
    productores: list[ProductorDemo]
    operaciones: list[OperacionDemo]


def _weighted(rng: random.Random, weights: dict[str, int]) -> str:
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _money(value: Decimal, step: str) -> Decimal:
    quantum = Decimal(step)
    return (value / quantum).quantize(Decimal(1), rounding=ROUND_HALF_UP) * quantum


def _harvest_window(grano: str, after: date) -> tuple[date, date]:
    """First harvest window of `grano` starting after `after`."""
    m_from, d_from, m_to, d_to = VENTANAS_COSECHA[grano]
    for year in (after.year, after.year + 1, after.year + 2):
        start = date(year, m_from, d_from)
        if start > after:
            end_year = year + 1 if m_to < m_from else year
            return start, date(end_year, m_to, d_to)
    raise AssertionError("unreachable: a window exists within two years")


def _productores(rng: random.Random, seed: int) -> list[ProductorDemo]:
    productores: list[ProductorDemo] = []
    used_names: set[str] = set()
    used_bodies: set[int] = set()
    while len(productores) < N_PRODUCTORES:
        name = f"{rng.choice(_NOMBRES)} Demo {rng.choice(_SOCIEDADES)}"
        body = rng.randint(10_000_000, 99_999_999)
        cuit = fictitious_cuit(body)
        if name in used_names or body in used_bodies or cuit is None:
            continue
        used_names.add(name)
        used_bodies.add(body)
        localidad, provincia = rng.choice(LOCALIDADES)
        index = len(productores)
        productores.append(
            ProductorDemo(
                id=uuid.uuid5(_NAMESPACE, f"{seed}:productor:{index}"),
                razon_social=name,
                cuit=cuit,
                localidad=localidad,
                provincia=provincia,
            )
        )
    return productores


def _operacion(
    rng: random.Random, seed: int, index: int, productor: ProductorDemo
) -> OperacionDemo:
    grano = _weighted(rng, GRANO_PESOS)
    tipo = _weighted(rng, TIPO_PESOS)
    # Truckloads: log-normal around ~8 trucks (240 t), capped to 1..60 trucks.
    camiones = min(60, max(1, round(rng.lognormvariate(math.log(8), 0.8))))
    toneladas = Decimal(camiones * TONELADAS_POR_CAMION)
    fecha_operacion = ANCHOR_DATE - timedelta(days=rng.randint(0, 365))

    if tipo == "venta_forward":
        desde, hasta = _harvest_window(grano, fecha_operacion + timedelta(days=30))
    else:
        desde = fecha_operacion
        hasta = fecha_operacion + timedelta(days=rng.randint(7, 30))

    if tipo == "a_fijar":
        precio, moneda = None, "USD"
    elif tipo == "venta_disponible" and rng.random() < 0.6:
        moneda = "ARS"
        precio = _money(REF_ARS[grano] * Decimal(str(rng.uniform(0.75, 1.05))), "100")
    else:
        moneda = "USD"
        precio = _money(REF_USD[grano] * Decimal(str(rng.uniform(0.85, 1.08))), "0.5")

    draw = rng.random()
    if hasta < ANCHOR_DATE:
        estado = "entregada" if draw < 0.90 else ("anulada" if draw < 0.94 else "confirmada")
    else:
        estado = "anulada" if draw < 0.05 else "confirmada"

    return OperacionDemo(
        id=uuid.uuid5(_NAMESPACE, f"{seed}:operacion:{index}"),
        productor_id=productor.id,
        grano=grano,
        tipo=tipo,
        toneladas=toneladas,
        precio=precio,
        moneda=moneda,
        fecha_operacion=fecha_operacion,
        fecha_entrega_desde=desde,
        fecha_entrega_hasta=hasta,
        estado=estado,
    )


def generate(seed: int = DEFAULT_SEED) -> DemoDataset:
    """~40 producers and ~400 sales; deterministic for a given seed."""
    rng = random.Random(seed)
    productores = _productores(rng, seed)
    # A few large producers concentrate volume, as in a real portfolio (supuesto).
    pesos = [rng.paretovariate(1.5) for _ in productores]
    operaciones: list[OperacionDemo] = []
    seen: set[tuple[object, ...]] = set()
    while len(operaciones) < N_OPERACIONES:
        productor = rng.choices(productores, weights=pesos)[0]
        operacion = _operacion(rng, seed, len(operaciones), productor)
        if operacion.business_key in seen:  # never generate what `check` calls a duplicate
            continue
        seen.add(operacion.business_key)
        operaciones.append(operacion)
    return DemoDataset(productores=productores, operaciones=operaciones)
