from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.domain_config import load_rangos
from app.repositories.data_quality import CheckResult, run_checks
from tests.db.factories import add_operacion, add_precio, add_productor

Sessions = async_sessionmaker[AsyncSession]


async def _results(sessions: Sessions) -> dict[str, CheckResult]:
    async with sessions() as session:
        return {r.name: r for r in await run_checks(session, load_rangos().ranges)}


async def _plant_clean_baseline(session: AsyncSession) -> None:
    """A week of plausible prices and two well-formed sales: every check passes on this."""
    for day in (2, 3, 4, 5, 6, 9):  # Mon 2026-11-02 .. Mon 2026-11-09, weekend skipped
        await add_precio(session, fecha=date(2026, 11, day), precio=570000)
        await add_precio(
            session,
            fecha=date(2026, 11, day),
            precio=350,
            tipo="futuro",
            posicion="MAY27",
            moneda="USD",
        )
    productor = await add_productor(session)
    await add_operacion(session, productor)
    await add_operacion(session, productor, tipo="a_fijar", precio=None, toneladas=600)


def _failing(results: dict[str, CheckResult]) -> set[str]:
    return {name for name, result in results.items() if not result.ok}


async def test_clean_data_passes_every_check(sessions: Sessions) -> None:
    """Protects against false alarms; rejects a check that fails on well-formed data."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)

    results = await _results(sessions)

    assert _failing(results) == set()
    assert len(results) == 7


async def test_detects_non_positive_price(sessions: Sessions) -> None:
    """Protects price integrity; rejects a zero price passing the check unnoticed."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        await add_precio(session, fecha=date(2026, 11, 10), precio=0)

    results = await _results(sessions)

    assert results["precio_no_positivo"].affected == 1
    assert "2026-11-10" in (results["precio_no_positivo"].example or "")


async def test_detects_price_outside_plausible_range(sessions: Sessions) -> None:
    """Protects against unit/decimal errors; rejects soja at 575 ARS/t (typed in thousands)."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        await add_precio(session, fecha=date(2026, 11, 10), precio=575)

    results = await _results(sessions)

    assert _failing(results) == {"precio_fuera_de_rango"}
    assert results["precio_fuera_de_rango"].affected == 1
    assert "575.00 ARS" in (results["precio_fuera_de_rango"].example or "")


async def test_detects_price_with_no_configured_range(sessions: Sessions) -> None:
    """Protects range coverage; rejects silently accepting a grain/currency without a range."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 11, 2), precio=570000)
    ranges = [r for r in load_rangos().ranges if not (r.grano == "soja" and r.moneda == "ARS")]

    async with sessions() as session:
        results = {r.name: r for r in await run_checks(session, ranges)}

    assert results["precio_fuera_de_rango"].affected == 1
    assert "sin rango configurado" in (results["precio_fuera_de_rango"].example or "")


async def test_detects_gap_longer_than_three_business_days(sessions: Sessions) -> None:
    """Protects series continuity; rejects a 4-business-day hole (Tue-Fri) going unreported."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 11, 2), precio=570000)  # Monday
        await add_precio(session, fecha=date(2026, 11, 9), precio=571000)  # next Monday

    results = await _results(sessions)

    assert results["hueco_en_serie"].affected == 1
    assert "4 días hábiles" in (results["hueco_en_serie"].example or "")


async def test_gap_of_exactly_three_business_days_is_tolerated(sessions: Sessions) -> None:
    """Protects the 3-day threshold; rejects flagging a Fri->Thu hole of exactly 3 days."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 11, 6), precio=570000)  # Friday
        await add_precio(session, fecha=date(2026, 11, 12), precio=571000)  # Thursday

    results = await _results(sessions)

    assert results["hueco_en_serie"].ok


async def test_detects_delivery_window_ending_before_it_starts(sessions: Sessions) -> None:
    """Protects delivery planning; rejects an operation whose window ends before it starts."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        productor = await add_productor(session, "Invertida Demo S.A.")
        await add_operacion(
            session,
            productor,
            fecha_entrega_desde=date(2026, 12, 10),
            fecha_entrega_hasta=date(2026, 12, 1),
        )

    results = await _results(sessions)

    assert _failing(results) == {"entrega_invertida"}
    assert "Invertida Demo" in (results["entrega_invertida"].example or "")


async def test_detects_non_positive_tons(sessions: Sessions) -> None:
    """Protects sold-position totals; rejects an operation with 0 tons passing the check."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        productor = await add_productor(session, "Cero Demo S.A.")
        await add_operacion(session, productor, toneladas=0)

    results = await _results(sessions)

    assert _failing(results) == {"toneladas_no_positivas"}
    assert results["toneladas_no_positivas"].affected == 1


async def test_detects_fixed_price_sale_without_price(sessions: Sessions) -> None:
    """Protects fixed-price sales; rejects a forward sale with no price (a_fijar may have none)."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        productor = await add_productor(session)
        await add_operacion(session, productor, tipo="venta_forward", precio=None)

    results = await _results(sessions)

    assert _failing(results) == {"precio_fijo_sin_precio"}
    assert results["precio_fijo_sin_precio"].affected == 1


async def test_detects_duplicated_operation(sessions: Sessions) -> None:
    """Protects against double loads; rejects the same sale loaded twice going unnoticed."""
    async with sessions.begin() as session:
        await _plant_clean_baseline(session)
        productor = await add_productor(session, "Doble Demo S.A.")
        await add_operacion(session, productor, toneladas=450)
        await add_operacion(session, productor, toneladas=450)

    results = await _results(sessions)

    assert _failing(results) == {"operacion_duplicada"}
    assert results["operacion_duplicada"].affected == 2
    assert "2 copias" in (results["operacion_duplicada"].example or "")


async def test_annulled_copy_is_not_a_duplicate(sessions: Sessions) -> None:
    """Protects the annul-and-reload workflow; rejects flagging a sale whose copy was annulled."""
    async with sessions.begin() as session:
        productor = await add_productor(session)
        await add_operacion(session, productor, toneladas=450)
        await add_operacion(session, productor, toneladas=450, estado="anulada")

    results = await _results(sessions)

    assert results["operacion_duplicada"].ok
