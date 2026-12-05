from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ingest.commands import load_demo, load_estimaciones, load_precios
from app.ingest.precios import PrecioRow, write_precios_csv
from app.repositories.ingest import upsert_precios

Sessions = async_sessionmaker[AsyncSession]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


async def _snapshot(sessions: Sessions, query: str) -> list[tuple[object, ...]]:
    async with sessions() as session:
        return [tuple(row) for row in (await session.execute(text(query))).all()]


def _row(fecha: date, precio: str, **overrides: object) -> PrecioRow:
    values: dict[str, object] = {
        "fecha": fecha,
        "grano": "soja",
        "tipo": "pizarra",
        "plaza": "Rosario",
        "precio": Decimal(precio),
        "moneda": "ARS",
        "fuente": "test (ficticio)",
        "es_ilustrativo": True,
    }
    values.update(overrides)
    return PrecioRow.model_validate(values)


async def test_precios_load_twice_keeps_one_row_per_key(sessions: Sessions, tmp_path: Path) -> None:
    """Protects re-runs of the price load; rejects duplicated rows after loading the CSV twice."""
    csv_path = tmp_path / "precios.csv"
    write_precios_csv(
        csv_path,
        [
            _row(date(2026, 12, 2), "570000"),
            _row(date(2026, 12, 3), "575000"),
            _row(date(2026, 12, 4), "344.5", tipo="futuro", posicion="MAY27", moneda="USD"),
        ],
    )
    query = "SELECT fecha, tipo, posicion, precio FROM precios ORDER BY fecha"

    first = await load_precios(sessions, csv_path)
    after_first = await _snapshot(sessions, query)
    second = await load_precios(sessions, csv_path)

    assert "3 nuevas, 0 actualizadas" in first
    assert "0 nuevas, 3 actualizadas" in second
    assert await _snapshot(sessions, query) == after_first
    assert len(after_first) == 3


async def test_precios_reload_updates_a_corrected_value(sessions: Sessions, tmp_path: Path) -> None:
    """Protects source corrections; rejects keeping the old price when the CSV fixes it."""
    csv_path = tmp_path / "precios.csv"
    write_precios_csv(csv_path, [_row(date(2026, 12, 3), "575000")])
    await load_precios(sessions, csv_path)
    write_precios_csv(csv_path, [_row(date(2026, 12, 3), "576000")])

    await load_precios(sessions, csv_path)

    assert await _snapshot(sessions, "SELECT precio FROM precios") == [(Decimal("576000.00"),)]


async def test_demo_load_twice_is_identical(sessions: Sessions) -> None:
    """Protects the fixed-seed demo; rejects a second load that adds or changes rows."""
    query_p = "SELECT id, razon_social, cuit FROM productores ORDER BY id"
    query_o = "SELECT id, productor_id, toneladas, precio, estado FROM operaciones ORDER BY id"

    await load_demo(sessions)
    productores, operaciones = (
        await _snapshot(sessions, query_p),
        await _snapshot(sessions, query_o),
    )
    await load_demo(sessions)

    assert len(productores) == 40
    assert len(operaciones) == 400
    assert await _snapshot(sessions, query_p) == productores
    assert await _snapshot(sessions, query_o) == operaciones


async def test_estimaciones_load_twice_is_identical(sessions: Sessions) -> None:
    """Protects re-runs of the MAGyP load; rejects duplicates or other crops sneaking in."""
    query = (
        "SELECT cultivo, campania, departamento_id, produccion_tm, rendimiento_kgxha"
        " FROM estimaciones_agricolas ORDER BY cultivo, departamento_id"
    )
    path = FIXTURES / "estimaciones_sample.csv"

    first = await load_estimaciones(sessions, path)
    after_first = await _snapshot(sessions, query)
    await load_estimaciones(sessions, path)

    assert "6 filas leídas, 6 nuevas" in first
    assert await _snapshot(sessions, query) == after_first
    assert {row[0] for row in after_first} == {"soja total", "soja 2da", "maíz", "girasol"}
    assert ("soja 2da", "2023/2024", "22049", None, None) in after_first


async def test_excluded_price_is_not_loaded_and_is_deleted(
    sessions: Sessions, tmp_path: Path
) -> None:
    """Protects reviewed exclusions; rejects loading the excluded price or keeping an old copy."""
    excluded = _row(date(2025, 11, 18), "257.3", grano="maiz", fuente="granos.ar")
    async with sessions.begin() as session:
        await upsert_precios(session, [excluded])  # loaded before the exclusion existed
    csv_path = tmp_path / "precios.csv"
    write_precios_csv(csv_path, [excluded, _row(date(2025, 11, 19), "258500", grano="maiz")])

    message = await load_precios(sessions, csv_path)

    assert "1 excluida(s)" in message
    assert "1 borrada(s)" in message
    rows = await _snapshot(sessions, "SELECT fecha, precio FROM precios")
    assert rows == [(date(2025, 11, 19), Decimal("258500.00"))]
