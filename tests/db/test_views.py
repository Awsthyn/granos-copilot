from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories import market as market_repo
from tests.db.factories import add_operacion, add_precio, add_productor

Sessions = async_sessionmaker[AsyncSession]


async def test_posicion_excludes_annulled_and_splits_pending(sessions: Sessions) -> None:
    """Protects the sold position; rejects counting annulled tons or delivered tons as pending."""
    async with sessions.begin() as session:
        productor = await add_productor(session, "Posicion Demo S.A.")
        await add_operacion(session, productor, toneladas=300, estado="confirmada")
        await add_operacion(session, productor, toneladas=200, estado="entregada", precio=351)
        await add_operacion(session, productor, toneladas=999, estado="anulada", precio=352)
        await add_operacion(session, productor, tipo="a_fijar", precio=None, toneladas=150)
        await add_operacion(session, productor, grano="maiz", toneladas=90, precio=180)

    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT grano, tipo, operaciones, toneladas_vendidas, toneladas_entregadas,"
                    " toneladas_pendientes FROM v_posicion_productor ORDER BY grano, tipo"
                )
            )
        ).all()

    assert [tuple(r) for r in rows] == [
        ("maiz", "venta_disponible", 1, Decimal(90), Decimal(0), Decimal(90)),
        ("soja", "a_fijar", 1, Decimal(150), Decimal(0), Decimal(150)),
        ("soja", "venta_disponible", 2, Decimal(500), Decimal(200), Decimal(300)),
    ]


async def test_ultimo_precio_returns_latest_row_per_series(sessions: Sessions) -> None:
    """Protects 'latest price' answers; rejects an older row or merged futures positions."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 12, 2), precio=570000)
        await add_precio(session, fecha=date(2026, 12, 3), precio=575000, es_ilustrativo=False)
        for fecha, may, jul in ((date(2026, 12, 3), 344, 352), (date(2026, 12, 4), 345, 353)):
            for posicion, precio in (("MAY27", may), ("JUL27", jul)):
                await add_precio(
                    session,
                    fecha=fecha,
                    precio=precio,
                    tipo="futuro",
                    posicion=posicion,
                    moneda="USD",
                )

    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT grano, tipo, posicion, fecha, precio, moneda, es_ilustrativo"
                    " FROM v_ultimo_precio ORDER BY tipo, posicion"
                )
            )
        ).all()

    assert [tuple(r) for r in rows] == [
        ("soja", "futuro", "JUL27", date(2026, 12, 4), Decimal(353), "USD", True),
        ("soja", "futuro", "MAY27", date(2026, 12, 4), Decimal(345), "USD", True),
        ("soja", "pizarra", None, date(2026, 12, 3), Decimal(575000), "ARS", False),
    ]


async def test_variacion_compares_with_previous_available_day(sessions: Sessions) -> None:
    """Protects daily change; rejects comparing across series or failing over a weekend."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 11, 26), precio=500000)  # Thursday
        await add_precio(session, fecha=date(2026, 11, 27), precio=520000)  # Friday
        await add_precio(session, fecha=date(2026, 11, 30), precio=507000)  # Monday
        await add_precio(session, fecha=date(2026, 11, 30), precio=180, grano="maiz", moneda="USD")

    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT grano, fecha, fecha_anterior, variacion_abs, variacion_pct"
                    " FROM v_variacion_diaria ORDER BY grano, fecha"
                )
            )
        ).all()

    assert [tuple(r) for r in rows] == [
        ("maiz", date(2026, 11, 30), None, None, None),
        ("soja", date(2026, 11, 26), None, None, None),
        ("soja", date(2026, 11, 27), date(2026, 11, 26), Decimal(20000), Decimal("4.00")),
        ("soja", date(2026, 11, 30), date(2026, 11, 27), Decimal(-13000), Decimal("-2.50")),
    ]


async def test_prices_as_of_replays_a_past_day(sessions: Sessions) -> None:
    """Protects the brief evals' replay; rejects rows dated after as_of or a wrong previous day."""
    async with sessions.begin() as session:
        for fecha, precio in ((date(2026, 12, 1), 560000), (date(2026, 12, 2), 570000)):
            await add_precio(session, fecha=fecha, precio=precio)
        await add_precio(session, fecha=date(2026, 12, 3), precio=575000)
        await add_precio(
            session,
            fecha=date(2026, 12, 3),
            precio=345,
            tipo="futuro",
            posicion="MAY27",
            moneda="USD",
        )

    async with sessions() as session:
        past = await market_repo.prices_as_of(session, date(2026, 12, 2))
        today = await market_repo.prices_as_of(session, date(2026, 12, 31))
        latest = await market_repo.latest_prices(session)

    assert [(r.tipo, r.fecha, r.precio, r.fecha_anterior, r.variacion_abs) for r in past] == [
        ("pizarra", date(2026, 12, 2), Decimal(570000), date(2026, 12, 1), Decimal(10000)),
    ]
    assert today == latest
