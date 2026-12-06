from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.tools.base import ToolContext
from app.agent.tools.data_tools import (
    CampaignStatsInput,
    GetPositionInput,
    GetPricesInput,
    campaign_stats,
    get_position,
    get_prices,
)
from app.core.domain_config import get_domain_config
from app.db.session import create_engine, read_only_session, session_factory
from app.llm.fake import FakeProvider
from tests.db.factories import add_operacion, add_precio, add_productor

Sessions = async_sessionmaker[AsyncSession]
TODAY = date(2026, 12, 7)


def _ctx(sessions: Sessions) -> ToolContext:
    return ToolContext(
        readonly_sessions=sessions,
        embedder=FakeProvider(),
        domain=get_domain_config(),
        today=TODAY,
    )


# --- get_position --------------------------------------------------------------------------


async def test_ambiguous_producer_returns_candidates_and_no_position(sessions: Sessions) -> None:
    """Protects 'never pick alone'; rejects choosing one of two producers named alike."""
    async with sessions.begin() as session:
        for razon_social in ("La Calandria Demo S.A.", "La Calandria Demo S.R.L."):
            productor = await add_productor(session, razon_social)
            await add_operacion(session, productor)

    result = await get_position(_ctx(sessions), GetPositionInput(productor="calandria"))

    assert result.estado == "ambiguo"
    assert sorted(c.razon_social for c in result.candidatos) == [
        "La Calandria Demo S.A.",
        "La Calandria Demo S.R.L.",
    ]
    assert result.productor is None
    assert result.posiciones == []


async def test_full_name_resolves_and_returns_the_position(sessions: Sessions) -> None:
    """Protects position lookup; rejects mixing in another producer's or a cancelled sale."""
    async with sessions.begin() as session:
        target = await add_productor(session, "La Calandria Demo S.A.")
        other = await add_productor(session, "La Calandria Demo S.R.L.")
        await add_operacion(session, target, toneladas=300)
        await add_operacion(session, target, toneladas=200, estado="entregada")
        await add_operacion(session, target, toneladas=999, estado="anulada")
        await add_operacion(session, other, toneladas=50)

    result = await get_position(
        _ctx(sessions), GetPositionInput(productor="la calandria demo s.a.")
    )

    assert result.estado == "encontrado"
    [posicion] = result.posiciones
    assert (posicion.toneladas_vendidas, posicion.toneladas_entregadas) == (500, 200)
    assert posicion.toneladas_pendientes == 300
    assert result.datos_ficticios is True


async def test_fuzzy_only_match_is_offered_not_chosen(sessions: Sessions) -> None:
    """Protects against typos picking a producer; rejects auto-selecting a trigram match."""
    async with sessions.begin() as session:
        await add_operacion(session, await add_productor(session, "El Hornero Demo S.A."))

    result = await get_position(_ctx(sessions), GetPositionInput(productor="El Hornro Demo"))

    assert result.estado == "ambiguo"
    assert [c.razon_social for c in result.candidatos] == ["El Hornero Demo S.A."]
    assert result.posiciones == []


# --- get_prices ----------------------------------------------------------------------------


async def test_prices_latest_date_and_illustrative_flag(sessions: Sessions) -> None:
    """Protects price provenance; rejects a stale price or hiding that a price is illustrative."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 12, 3), precio=570000, es_ilustrativo=False)
        await add_precio(session, fecha=date(2026, 12, 4), precio=575000, es_ilustrativo=True)

    result = await get_prices(_ctx(sessions), GetPricesInput(grano="soja", tipo="pizarra"))

    [precio] = result.precios
    assert (precio.fecha, precio.precio, precio.es_ilustrativo) == (
        date(2026, 12, 4),
        Decimal(575000),
        True,
    )
    assert any("DATO ILUSTRATIVO" in f and "2026-12-04" in f for f in result.fuentes)


async def test_prices_for_a_day_without_data_point_to_the_previous_one(
    sessions: Sessions,
) -> None:
    """Protects 'no data, say so'; rejects returning another day's price as that day's."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 12, 4), precio=575000)

    result = await get_prices(_ctx(sessions), GetPricesInput(grano="soja", fecha=date(2026, 12, 7)))

    assert result.precios == []
    assert result.mensaje is not None
    assert "2026-12-04" in result.mensaje


# --- campaign_stats ------------------------------------------------------------------------


async def _add_estimacion(
    session: AsyncSession,
    depto: str,
    provincia: str,
    cosechada: int | None,
    produccion: int | None,
) -> None:
    await session.execute(
        text("""
            INSERT INTO estimaciones_agricolas (cultivo, campania, provincia, provincia_id,
                departamento, departamento_id, superficie_sembrada_ha, superficie_cosechada_ha,
                produccion_tm, rendimiento_kgxha)
            VALUES ('soja total', '2023/2024', :provincia, :pid, :depto, :depto, :sembrada,
                    :cosechada, :produccion, NULL)
        """),
        {
            "provincia": provincia,
            "pid": provincia[:2],
            "depto": depto,
            "sembrada": cosechada,
            "cosechada": cosechada,
            "produccion": produccion,
        },
    )


async def test_campaign_stats_aggregates_departments(sessions: Sessions) -> None:
    """Protects national totals; rejects a yield skewed by a department without production."""
    async with sessions.begin() as session:
        await _add_estimacion(session, "001", "Córdoba", 1000, 3000)
        await _add_estimacion(session, "002", "Santa Fe", 3000, 9600)
        await _add_estimacion(session, "003", "Santa Fe", 500, None)

    pais = await campaign_stats(_ctx(sessions), CampaignStatsInput(cultivo="soja"))
    cordoba = await campaign_stats(
        _ctx(sessions), CampaignStatsInput(cultivo="soja", provincia="cordoba")
    )

    assert (pais.campania, pais.ambito, pais.departamentos) == ("2023/2024", "total país", 3)
    assert pais.superficie_cosechada_ha == 4500
    assert pais.produccion_t == 12600
    assert pais.rendimiento_kg_ha == 3150  # 12600 t / 4000 ha with production
    assert (cordoba.ambito, cordoba.rendimiento_kg_ha) == ("Córdoba", 3000)
    assert "MAGyP" in pais.fuentes[0]


# --- read-only access ----------------------------------------------------------------------


async def test_tool_sessions_cannot_write_and_have_a_timeout(sessions: Sessions) -> None:
    """Protects ADR-002 at the DB; rejects a tool transaction that could write or run forever."""
    async with read_only_session(sessions) as session:
        assert await session.scalar(text("SHOW statement_timeout")) == "3s"

    with pytest.raises(DBAPIError, match="read-only transaction"):
        async with read_only_session(sessions) as session:
            await session.execute(text("DELETE FROM precios"))


async def test_readonly_role_reads_tool_tables_only(
    sessions: Sessions, migrated_database: str
) -> None:
    """Protects the read-only DB role; rejects a member that can write or read llm_calls."""
    async with sessions.begin() as session:
        await session.execute(
            text("""
                DO $$ BEGIN
                    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'granos_agent_test') THEN
                        CREATE ROLE granos_agent_test LOGIN PASSWORD 'test-only';
                    END IF;
                END $$
            """)
        )
        await session.execute(text("GRANT granos_readonly TO granos_agent_test"))
    url = make_url(migrated_database).set(username="granos_agent_test", password="test-only")
    engine = create_engine(url.render_as_string(hide_password=False))
    try:
        agent_sessions = session_factory(engine)
        async with agent_sessions() as session:
            assert await session.scalar(text("SELECT count(*) FROM v_ultimo_precio")) == 0
        for statement in (
            "INSERT INTO granos (codigo, nombre) VALUES ('soja', 'x')",
            "SELECT count(*) FROM llm_calls",
            "SELECT count(*) FROM agent_runs",
        ):
            with pytest.raises(DBAPIError, match="permission denied"):
                async with agent_sessions() as session:
                    await session.execute(text(statement))
    finally:
        await engine.dispose()


async def test_two_producers_with_the_same_exact_name_stay_ambiguous(sessions: Sessions) -> None:
    """Protects 'never pick alone'; rejects choosing the first of two identical names."""
    async with sessions.begin() as session:
        for _ in range(2):
            await add_operacion(session, await add_productor(session, "Los Talas Demo S.A."))

    result = await get_position(_ctx(sessions), GetPositionInput(productor="Los Talas Demo S.A."))

    assert result.estado == "ambiguo"
    assert len(result.candidatos) == 2
    assert result.posiciones == []
