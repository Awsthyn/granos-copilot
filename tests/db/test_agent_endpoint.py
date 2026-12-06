import json
from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import LLMResponse, ToolCall
from app.llm.fake import FakeProvider
from app.main import create_app
from app.routers.deps import get_agent_llm, get_sessions, get_today
from tests.conftest import make_settings
from tests.db.factories import add_precio

Sessions = async_sessionmaker[AsyncSession]
PREGUNTA = "¿A cuánto está la soja en pizarra?"
ANSWER = "La soja quedó en $ 575.000/t (granos.ar, precio del 2026-12-04)."


def _events(body: str) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def _script() -> FakeProvider:
    call = ToolCall(id="c1", name="get_prices", arguments={"grano": "soja", "tipo": "pizarra"})
    return FakeProvider(tool_responses=[LLMResponse("", tool_calls=(call,)), LLMResponse(ANSWER)])


Ask = Callable[..., Any]


@pytest.fixture
async def ask(sessions: Sessions) -> AsyncIterator[Ask]:
    clients: list[httpx.AsyncClient] = []

    async def run(fake: FakeProvider, *, limit: int = 20) -> httpx.Response:
        app = create_app(make_settings(agent_rate_limit_requests=limit))
        app.dependency_overrides[get_sessions] = lambda: sessions
        app.dependency_overrides[get_agent_llm] = lambda: fake
        app.dependency_overrides[get_today] = lambda: date(2026, 12, 7)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        clients.append(client)
        return await client.post("/agent", json={"pregunta": PREGUNTA})

    yield run
    for client in clients:
        await client.aclose()


async def _seed(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 12, 4), precio=575000, es_ilustrativo=False)


async def test_agent_streams_steps_answer_sources_and_logs_the_run(
    sessions: Sessions, ask: Ask
) -> None:
    """Protects the /agent contract and its audit log; rejects a run without steps or sources."""
    await _seed(sessions)

    response = await ask(_script())

    assert response.status_code == 200
    events = _events(response.text)
    names = [name for name, _ in events]
    assert names[0] == "step"
    assert names[-2:] == ["sources", "done"]
    assert events[0][1]["tool"] == "get_prices"
    assert events[0][1]["etiqueta"] == "consultando precios..."
    assert "".join(d["texto"] for n, d in events if n == "token") == ANSWER
    assert any("2026-12-04" in f for f in events[-2][1]["fuentes"])
    done = events[-1][1]
    assert (done["cached"], done["estado"]) == (False, "ok")
    async with sessions() as session:
        run = (
            await session.execute(
                text("SELECT estado, pasos, respuesta FROM agent_runs WHERE id = :id"),
                {"id": done["run_id"]},
            )
        ).one()
        steps = await session.scalar(text("SELECT count(*) FROM agent_steps"))
    assert tuple(run) == ("ok", 1, ANSWER)
    assert steps == 1


async def test_identical_question_within_ten_minutes_is_served_from_cache(
    sessions: Sessions, ask: Ask
) -> None:
    """Protects free-tier quota; rejects calling the LLM again for the same question."""
    await _seed(sessions)
    first = _events((await ask(_script())).text)
    second_fake = FakeProvider()

    second = _events((await ask(second_fake)).text)

    assert second_fake.calls == []
    assert second[-1][1] == {"run_id": first[-1][1]["run_id"], "cached": True}
    texts = ["".join(d["texto"] for n, d in evs if n == "token") for evs in (first, second)]
    assert texts[0] == texts[1] == ANSWER


async def test_rate_limit_per_ip_returns_429(sessions: Sessions, ask: Ask) -> None:
    """Protects quota from one client; rejects a third question past a limit of two."""
    await _seed(sessions)

    statuses = [(await ask(FakeProvider(), limit=2)).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]


async def test_discarded_draft_is_stored_in_agent_runs(sessions: Sessions, ask: Ask) -> None:
    """Protects the stored eval trail; rejects a run row without the draft the check rejected."""
    await _seed(sessions)
    call = ToolCall(id="c1", name="get_prices", arguments={"grano": "soja", "tipo": "pizarra"})
    invented = "La soja quedó en $ 612.000/t."
    fake = FakeProvider(
        tool_responses=[
            LLMResponse("", tool_calls=(call,)),
            LLMResponse(invented),
            LLMResponse(ANSWER),
        ]
    )

    done = _events((await ask(fake)).text)[-1][1]

    async with sessions() as session:
        drafts = await session.scalar(
            text("SELECT borradores_descartados FROM agent_runs WHERE id = :id"),
            {"id": done["run_id"]},
        )
    assert drafts is not None
    [draft] = drafts
    assert (draft["etapa"], draft["texto"]) == ("primer intento", invented)
