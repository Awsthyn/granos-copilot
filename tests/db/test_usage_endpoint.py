from collections.abc import AsyncIterator
from datetime import date, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import create_app
from app.routers.deps import get_sessions, get_today
from tests.conftest import make_settings
from tests.db.factories import add_productor

Sessions = async_sessionmaker[AsyncSession]
TODAY = date(2026, 12, 7)


@pytest.fixture
async def client(sessions: Sessions) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings())
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_today] = lambda: TODAY
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as instance:
        yield instance


async def _run(
    sessions: Sessions, created_at: str, *, estado: str = "ok", pregunta: str = "p"
) -> int:
    async with sessions.begin() as session:
        run_id = await session.scalar(
            text(
                "INSERT INTO agent_runs (created_at, pregunta, cache_key, prompt_version,"
                " provider, model, estado, respuesta)"
                " VALUES (:at, :pregunta, 'k', 'v', 'fake', 'm', :estado,"
                " 'respuesta') RETURNING id"
            ),
            {"at": datetime.fromisoformat(created_at), "pregunta": pregunta, "estado": estado},
        )
    assert run_id is not None
    return int(run_id)


async def _llm_call(
    sessions: Sessions, feature: str, latency: int, tokens: tuple[int, int] | None, ok: bool = True
) -> None:
    async with sessions.begin() as session:
        await session.execute(
            text(
                "INSERT INTO llm_calls (created_at, feature, operation, provider, model,"
                " input_tokens, output_tokens, latency_ms, ok)"
                " VALUES ('2026-12-06T15:00:00Z', :feature, 'generate', 'fake', 'm', :tin, :tout,"
                " :latency, :ok)"
            ),
            {
                "at": datetime.fromisoformat("2026-12-06T15:00:00+00:00"),
                "feature": feature,
                "tin": tokens[0] if tokens else None,
                "tout": tokens[1] if tokens else None,
                "latency": latency,
                "ok": ok,
            },
        )


async def _brief(sessions: Sessions, brief_date: str, created_at: str, *, fallback: bool) -> None:
    async with sessions.begin() as session:
        await session.execute(
            text(
                "INSERT INTO briefs (created_at, brief_date, snapshot_date, titulo, bullets,"
                " cierre, cifras_usadas, texto, texto_telegram, fallback, stale, llm_attempts,"
                " provider, model)"
                " VALUES (:at, :d, :d, 'T',"
                " '[]', 'c', '[]', :texto, 't', :fallback, false, 1, 'fake', 'm')"
            ),
            {
                "at": datetime.fromisoformat(created_at),
                "d": date.fromisoformat(brief_date),
                "texto": f"informe {created_at}",
                "fallback": fallback,
            },
        )


async def _feedback(
    client: httpx.AsyncClient, run_id: int, valor: str, comentario: str | None = None
) -> httpx.Response:
    body: dict[str, Any] = {"run_id": run_id, "valor": valor, "comentario": comentario}
    return await client.post("/feedback", json=body)


async def test_feedback_is_stored_and_a_second_vote_replaces_it(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects one opinion per answer; rejects two votes counted for the same run."""
    run_id = await _run(sessions, "2026-12-06T15:00:00Z")

    first = await _feedback(client, run_id, "positivo")
    second = await _feedback(client, run_id, "negativo", "  No era la posición correcta  ")

    assert (first.status_code, second.status_code) == (204, 204)
    async with sessions() as session:
        rows = (await session.execute(text("SELECT valor, comentario FROM agent_feedback"))).all()
    assert [tuple(r) for r in rows] == [("negativo", "No era la posición correcta")]


async def test_feedback_on_unknown_run_is_404(client: httpx.AsyncClient) -> None:
    """Protects referential sense; rejects feedback about an answer that never existed."""
    response = await _feedback(client, 999, "positivo")

    assert response.status_code == 404


async def test_feedback_rejects_values_other_than_thumbs(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects the vote vocabulary; rejects a free-form rating."""
    run_id = await _run(sessions, "2026-12-06T15:00:00Z")

    response = await _feedback(client, run_id, "5 estrellas")

    assert response.status_code == 422


async def test_usage_report_counts_days_feedback_briefs_and_llm(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects the follow-up metrics; rejects UTC days, old runs or votes leaking in."""
    # 01:00 UTC on the 7th is still the 6th in Buenos Aires.
    late = await _run(sessions, "2026-12-07T01:00:00Z", pregunta="¿soja hoy?")
    noon = await _run(sessions, "2026-12-06T15:00:00Z", estado="error")
    today = await _run(sessions, "2026-12-07T14:00:00Z")
    old = await _run(sessions, "2026-10-01T15:00:00Z")
    await _feedback(client, late, "negativo", "Faltó la fuente")
    await _feedback(client, noon, "positivo")
    await _feedback(client, today, "positivo")
    await _feedback(client, old, "negativo", "viejo")
    await _llm_call(sessions, "agent", 1000, (100, 20))
    await _llm_call(sessions, "agent", 3000, None, ok=False)
    await _llm_call(sessions, "extraction", 2000, (500, 80))
    await _brief(sessions, "2026-12-05", "2026-12-05T12:00:00Z", fallback=False)
    await _brief(sessions, "2026-12-06", "2026-12-06T12:00:00Z", fallback=False)
    await _brief(sessions, "2026-12-06", "2026-12-06T13:00:00Z", fallback=True)  # forced redo

    body = (await client.get("/metrics/usage", params={"dias": 30})).json()

    assert body["consultas_por_dia"] == [
        {"fecha": "2026-12-06", "consultas": 2, "errores": 1},
        {"fecha": "2026-12-07", "consultas": 1, "errores": 0},
    ]
    assert body["feedback"] == {"positivos": 2, "negativos": 1, "porcentaje_positivo": 66.7}
    [negative] = body["comentarios_negativos"]
    assert (negative["pregunta"], negative["comentario"]) == ("¿soja hoy?", "Faltó la fuente")
    assert body["informes"] == {"generados": 2, "fallbacks": 1}
    by_feature = {f["feature"]: f for f in body["llm_por_feature"]}
    assert by_feature["agent"] == {
        "feature": "agent",
        "llamadas": 2,
        "errores": 1,
        "tokens_entrada": 100,
        "tokens_salida": 20,
        "latencia_media_ms": 2000,
    }
    assert by_feature["extraction"]["tokens_entrada"] == 500
    assert body["extraccion"]["revisadas"] == 0


async def test_usage_report_without_votes_has_no_percentage(client: httpx.AsyncClient) -> None:
    """Protects an empty start; rejects a division by zero or a made-up 0 %."""
    body = (await client.get("/metrics/usage")).json()

    assert body["feedback"]["porcentaje_positivo"] is None
    assert body["consultas_por_dia"] == []


async def test_brief_history_is_public_and_newest_first(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects /informes; rejects a history that needs the brief token or loses order."""
    await _brief(sessions, "2026-12-05", "2026-12-05T12:00:00Z", fallback=False)
    await _brief(sessions, "2026-12-06", "2026-12-06T12:00:00Z", fallback=True)

    response = await client.get("/briefs")

    assert response.status_code == 200
    items = response.json()
    assert [(i["brief_date"], i["fallback"]) for i in items] == [
        ("2026-12-06", True),
        ("2026-12-05", False),
    ]
    assert items[0]["texto"] == "informe 2026-12-06T12:00:00Z"


async def test_producer_search_lists_candidates_without_choosing(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects the reviewer's producer picker; rejects hiding one of two matching names."""
    async with sessions.begin() as session:
        await add_productor(session, "La Calandria Demo S.A.")
        await add_productor(session, "La Calandria Demo Hnos. S.H.")
        await add_productor(session, "Los Talas Demo S.A.S.")

    response = await client.get("/productores", params={"q": "calandria"})

    assert response.status_code == 200
    names = sorted(p["razon_social"] for p in response.json())
    assert names == ["La Calandria Demo Hnos. S.H.", "La Calandria Demo S.A."]
    assert {p["match"] for p in response.json()} == {"contiene"}
