"""Read access to the price views for the market snapshot."""

from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.market_snapshot import PriceRow

_LATEST_WITH_CHANGE = text("""
SELECT u.grano, u.tipo, u.plaza, u.posicion, u.fecha, u.precio, u.moneda, u.fuente,
       u.es_ilustrativo, v.fecha_anterior, v.precio_anterior, v.variacion_abs, v.variacion_pct
FROM v_ultimo_precio u
LEFT JOIN v_variacion_diaria v
       ON v.grano = u.grano AND v.tipo = u.tipo AND v.plaza = u.plaza
      AND v.posicion IS NOT DISTINCT FROM u.posicion
      AND v.moneda = u.moneda AND v.fecha = u.fecha
ORDER BY u.grano, u.tipo, u.posicion
""")


async def latest_prices(session: AsyncSession) -> list[PriceRow]:
    """Latest row of every price series, with its change vs the previous available day."""
    result = await session.execute(_LATEST_WITH_CHANGE)
    return [PriceRow(*row) for row in result]


# Same rows as _LATEST_WITH_CHANGE, but as the views would have answered on `as_of`: only
# prices dated on or before it count. Used by the brief evals to replay past days.
_AS_OF_WITH_CHANGE = text("""
WITH serie AS (
    SELECT g.codigo AS grano, pr.tipo, pr.plaza, pr.posicion, pr.fecha, pr.precio, pr.moneda,
           pr.fuente, pr.es_ilustrativo,
           lag(pr.fecha) OVER w AS fecha_anterior,
           lag(pr.precio) OVER w AS precio_anterior
    FROM precios pr
    JOIN granos g ON g.id = pr.grano_id
    WHERE pr.fecha <= :as_of
    WINDOW w AS (PARTITION BY pr.grano_id, pr.tipo, pr.plaza, pr.posicion, pr.moneda
                 ORDER BY pr.fecha)
)
SELECT * FROM (
    SELECT DISTINCT ON (grano, tipo, plaza, posicion)
           grano, tipo, plaza, posicion, fecha, precio, moneda, fuente, es_ilustrativo,
           fecha_anterior, precio_anterior,
           precio - precio_anterior AS variacion_abs,
           round((precio - precio_anterior) / nullif(precio_anterior, 0) * 100, 2)
               AS variacion_pct
    FROM serie
    ORDER BY grano, tipo, plaza, posicion, fecha DESC
) ultimo
ORDER BY grano, tipo, posicion
""")


async def prices_as_of(session: AsyncSession, as_of: date) -> list[PriceRow]:
    """`latest_prices` as it would have been on `as_of` (rows dated later are ignored)."""
    result = await session.execute(_AS_OF_WITH_CHANGE, {"as_of": as_of})
    return [PriceRow(*row) for row in result]
