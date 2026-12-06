import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.fake import FakeProvider
from app.main import create_app
from app.routers.deps import get_rag_llm, get_sessions
from app.services.normas_search import NOT_FOUND_MESSAGE
from tests.conftest import make_settings
from tests.db.normas_factories import add_chunk, add_documento, query_vector, unrelated_vector

Sessions = async_sessionmaker[AsyncSession]
PREGUNTA = "¿Cuándo se toma la muestra?"
VALID = "[Norma XVII Soja, 4, p. 3]"
INVENTED = "[Norma XII Maíz, 2, p. 1]"


def _events(body: str) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


async def _seed(sessions: Sessions, *, related: bool) -> None:
    async with sessions.begin() as session:
        documento = await add_documento(session, "Norma XVII Soja", ["soja"])
        vector = query_vector(PREGUNTA) if related else unrelated_vector("x")
        await add_chunk(session, documento, vector, seccion="4", paginas=(3, 4))


def _client(sessions: Sessions, fake: FakeProvider) -> httpx.AsyncClient:
    app = create_app(make_settings())
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_rag_llm] = lambda: fake
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def ask(sessions: Sessions) -> AsyncIterator[Any]:
    clients: list[httpx.AsyncClient] = []

    async def run(fake: FakeProvider) -> list[tuple[str, Any]]:
        client = _client(sessions, fake)
        clients.append(client)
        response = await client.post("/normas/ask", json={"pregunta": PREGUNTA, "grano": "soja"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return _events(response.text)

    yield run
    for client in clients:
        await client.aclose()


async def test_invented_citation_never_reaches_the_stream(sessions: Sessions, ask: Any) -> None:
    """Protects verified citations end to end; rejects streaming a citation to an unseen doc."""
    await _seed(sessions, related=True)
    fake = FakeProvider(responses=[f"Se toma al descargar {VALID}. La merma es fija {INVENTED}."])

    events = await ask(fake)

    names = [name for name, _ in events]
    assert names[0] == "sources"
    assert names[-2:] == ["citations", "done"]
    streamed = "".join(data["texto"] for name, data in events if name == "token")
    assert INVENTED not in streamed
    assert VALID in streamed
    citations = events[-2][1]
    assert [c["texto"] for c in citations["descartadas"]] == [INVENTED]
    assert citations["respaldada"] is True
    assert citations["texto_verificado"] == f"Se toma al descargar {VALID}. La merma es fija."


async def test_below_threshold_says_not_found_without_calling_the_llm(
    sessions: Sessions, ask: Any
) -> None:
    """Protects 'no encontré'; rejects an LLM answer built on passages below the score floor."""
    await _seed(sessions, related=False)
    fake = FakeProvider(responses=["No debería usarse."])

    events = await ask(fake)

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["code"] == "no_results"
    assert events[0][1]["message"] == NOT_FOUND_MESSAGE
    assert "reformular" in events[0][1]["message"]
    assert [call.method for call in fake.calls] == ["embed"]


async def test_answer_with_no_valid_citation_is_replaced(sessions: Sessions, ask: Any) -> None:
    """Protects 'only cited facts'; rejects showing an answer none of whose citations hold."""
    await _seed(sessions, related=True)
    fake = FakeProvider(responses=[f"La merma es del 2% {INVENTED}."])

    events = await ask(fake)

    citations = dict(events)["citations"]
    assert citations["respaldada"] is False
    assert citations["texto_verificado"] == NOT_FOUND_MESSAGE


async def test_system_prompt_forbids_advice_and_shrink_values(sessions: Sessions, ask: Any) -> None:
    """Protects CNV and ADR-010 rules; rejects a prompt without the no-advice or no-merma rule."""
    await _seed(sessions, related=True)
    fake = FakeProvider(responses=[f"Se toma al descargar {VALID}."])

    await ask(fake)

    [stream_call] = [call for call in fake.calls if call.method == "stream"]
    assert stream_call.system is not None
    assert "No des recomendaciones de compra, venta ni cobertura" in stream_call.system
    assert "No des valores numéricos de tablas de mermas" in stream_call.system
