"""Data-quality queries over stored data. Each returns affected rows and one example.

Business days are Monday to Friday: there is no sourced holiday calendar in `config/` yet, so
a holiday counts as a missing business day (the check errs on the side of reporting).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import TextClause, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Numeric, String

from app.core.domain_config import PriceRange

MAX_HABILES_SIN_DATO = 3


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    description: str
    affected: int
    example: str | None

    @property
    def ok(self) -> bool:
        return self.affected == 0


_SERIE = "g.codigo || ' ' || pr.tipo || ' ' || pr.plaza || coalesce(' ' || pr.posicion, '')"

_PRECIO_NO_POSITIVO = text(f"""
SELECT count(*) OVER () AS affected,
       {_SERIE} || ' ' || pr.fecha || ': ' || pr.precio || ' ' || pr.moneda AS example
FROM precios pr JOIN granos g ON g.id = pr.grano_id
WHERE pr.precio <= 0
ORDER BY pr.fecha, pr.id
LIMIT 1
""")

_PRECIO_FUERA_DE_RANGO = text(f"""
WITH r AS (
    SELECT * FROM unnest(:granos, :monedas, :mins, :maxs) AS r(grano, moneda, min_p, max_p)
)
SELECT count(*) OVER () AS affected,
       {_SERIE} || ' ' || pr.fecha || ': ' || pr.precio || ' ' || pr.moneda ||
       coalesce(' (rango ' || r.min_p || '-' || r.max_p || ')', ' (sin rango configurado)')
           AS example
FROM precios pr
JOIN granos g ON g.id = pr.grano_id
LEFT JOIN r ON r.grano = g.codigo AND r.moneda = pr.moneda
WHERE pr.precio > 0
  AND (r.grano IS NULL OR pr.precio < r.min_p OR pr.precio > r.max_p)
ORDER BY pr.fecha, pr.id
LIMIT 1
""").bindparams(
    bindparam("granos", type_=ARRAY(String)),
    bindparam("monedas", type_=ARRAY(String)),
    bindparam("mins", type_=ARRAY(Numeric)),
    bindparam("maxs", type_=ARRAY(Numeric)),
)

_HUECO_SERIE = text(f"""
WITH s AS (
    SELECT pr.*, lag(pr.fecha) OVER (
        PARTITION BY pr.grano_id, pr.tipo, pr.plaza, pr.posicion, pr.moneda ORDER BY pr.fecha
    ) AS fecha_anterior
    FROM precios pr
), gaps AS (
    SELECT s.*,
           (SELECT count(*) FROM generate_series(s.fecha_anterior + 1, s.fecha - 1,
                                                 interval '1 day') AS d
            WHERE extract(isodow FROM d) < 6) AS habiles_sin_dato
    FROM s
    WHERE s.fecha_anterior IS NOT NULL AND s.fecha - s.fecha_anterior > 1
)
SELECT count(*) OVER () AS affected,
       {_SERIE.replace("pr.", "gaps.")} || ': sin datos entre ' || gaps.fecha_anterior ||
       ' y ' || gaps.fecha || ' (' || gaps.habiles_sin_dato || ' días hábiles)' AS example
FROM gaps JOIN granos g ON g.id = gaps.grano_id
WHERE gaps.habiles_sin_dato > :max_habiles
ORDER BY gaps.fecha, gaps.id
LIMIT 1
""")

_OPERACION = (
    "p.razon_social || ' ' || g.codigo || ' ' || o.tipo || ' ' || o.toneladas || ' t, op. ' ||"
    " o.fecha_operacion"
)
_FROM_OPERACIONES = (
    "FROM operaciones o JOIN productores p ON p.id = o.productor_id"
    " JOIN granos g ON g.id = o.grano_id"
)


def _operaciones_where(condition: str, detail: str) -> str:
    return f"""
SELECT count(*) OVER () AS affected, {_OPERACION} || {detail} AS example
{_FROM_OPERACIONES}
WHERE {condition}
ORDER BY o.fecha_operacion, o.id
LIMIT 1
"""


_ENTREGA_INVERTIDA = text(
    _operaciones_where(
        "o.fecha_entrega_hasta < o.fecha_entrega_desde",
        "' (entrega ' || o.fecha_entrega_desde || ' a ' || o.fecha_entrega_hasta || ')'",
    )
)
_TONELADAS_NO_POSITIVAS = text(_operaciones_where("o.toneladas <= 0", "''"))
_PRECIO_FIJO_SIN_PRECIO = text(
    _operaciones_where("o.tipo IN ('venta_disponible', 'venta_forward') AND o.precio IS NULL", "''")
)

# Same producer, grain, type, tons, price, currency and dates more than once (annulled ones
# excluded): most likely the same confirmation loaded twice. Prices cannot repeat: the unique
# key (fecha, grano, tipo, plaza, posicion) rejects them on insert.
_DUPLICADOS = text(f"""
WITH d AS (
    SELECT o.*, count(*) OVER (
        PARTITION BY o.productor_id, o.grano_id, o.tipo, o.toneladas, o.precio, o.moneda,
                     o.fecha_operacion, o.fecha_entrega_desde, o.fecha_entrega_hasta
    ) AS copias
    FROM operaciones o
    WHERE o.estado <> 'anulada'
)
SELECT count(*) OVER () AS affected,
       {_OPERACION.replace("o.", "d.")} || ' (' || d.copias || ' copias)' AS example
FROM d JOIN productores p ON p.id = d.productor_id JOIN granos g ON g.id = d.grano_id
WHERE d.copias > 1
ORDER BY d.fecha_operacion, d.id
LIMIT 1
""")


async def _run(
    session: AsyncSession, name: str, description: str, query: TextClause, **params: object
) -> CheckResult:
    row = (await session.execute(query, params)).first()
    if row is None:
        return CheckResult(name, description, 0, None)
    return CheckResult(name, description, int(row.affected), str(row.example))


async def run_checks(session: AsyncSession, ranges: Sequence[PriceRange]) -> list[CheckResult]:
    """Run every data-quality check, in a fixed order."""
    return [
        await _run(session, "precio_no_positivo", "Precios <= 0", _PRECIO_NO_POSITIVO),
        await _run(
            session,
            "precio_fuera_de_rango",
            "Precios fuera del rango plausible (config/rangos_precios.yaml)",
            _PRECIO_FUERA_DE_RANGO,
            granos=[r.grano for r in ranges],
            monedas=[r.moneda for r in ranges],
            mins=[r.min for r in ranges],
            maxs=[r.max for r in ranges],
        ),
        await _run(
            session,
            "hueco_en_serie",
            f"Huecos de más de {MAX_HABILES_SIN_DATO} días hábiles en una serie de precios",
            _HUECO_SERIE,
            max_habiles=MAX_HABILES_SIN_DATO,
        ),
        await _run(
            session,
            "entrega_invertida",
            "Operaciones con fecha_entrega_hasta < fecha_entrega_desde",
            _ENTREGA_INVERTIDA,
        ),
        await _run(
            session,
            "toneladas_no_positivas",
            "Operaciones con toneladas <= 0",
            _TONELADAS_NO_POSITIVAS,
        ),
        await _run(
            session,
            "precio_fijo_sin_precio",
            "Ventas a precio fijo (disponible/forward) sin precio",
            _PRECIO_FIJO_SIN_PRECIO,
        ),
        await _run(session, "operacion_duplicada", "Operaciones duplicadas", _DUPLICADOS),
    ]
