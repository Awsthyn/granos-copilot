"""Read access to the price views for the market snapshot."""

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
