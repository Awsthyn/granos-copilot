from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import UserMessage
from app.llm.fake import FakeProvider
from app.main import create_app
from app.routers.deps import get_brief_llm_factory, get_sessions, get_today
from app.services.daily_brief import DailyBrief
from tests.conftest import make_settings
from tests.db.factories import add_precio

Sessions = async_sessionmaker[AsyncSession]
TOKEN = "test-brief-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TODAY = date(2026, 12, 7)  # Monday after the Friday close below

BRIEF = DailyBrief(
    titulo="Soja estable",
    bullets=[
        "La soja quedó en $ 575.000/t, +0,88%.",
        "El futuro ENE27 cerró en US$ 359,0/t.",
        "El maíz quedó en $ 288.000/t.",
    ],
    cierre="Buen comienzo de semana.",
    cifras_usadas=["$ 575.000/t", "+0,88%", "US$ 359,0/t", "$ 288.000/t"],
)


async def _seed_prices(session: AsyncSession) -> None:
    await add_precio(session, fecha=date(2026, 12, 3), precio=570000, es_ilustrativo=False)
    await add_precio(session, fecha=date(2026, 12, 4), precio=575000, es_ilustrativo=False)
    await add_precio(
        session, fecha=date(2026, 12, 4), precio=288000, grano="maiz", es_ilustrativo=False
    )
    for posicion, precio in (("DIC26", 358), ("ENE27", 359), ("MAY27", 344), ("DISPO", 356.5)):
        await add_precio(
            session,
            fecha=date(2026, 12, 4),
            precio=precio,
            tipo="futuro",
            posicion=posicion,
            moneda="USD",
            es_ilustrativo=False,
        )


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(structured_responses=[BRIEF, BRIEF])


@pytest.fixture
async def client(sessions: Sessions, fake: FakeProvider) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings(brief_api_token=TOKEN))
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_brief_llm_factory] = lambda: lambda: fake
    app.dependency_overrides[get_today] = lambda: TODAY
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def _llm_calls(fake: FakeProvider) -> int:
    return sum(1 for call in fake.calls if call.method == "generate_structured")


async def test_brief_is_generated_from_the_views_and_stored(
    sessions: Sessions, client: httpx.AsyncClient, fake: FakeProvider
) -> None:
    """Protects the end-to-end brief; rejects a snapshot that ignores the views or isn't saved."""
    async with sessions.begin() as session:
        await _seed_prices(session)

    response = await client.get("/brief/daily", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert (body["fallback"], body["cached"], body["stale"]) == (False, False, False)
    assert body["snapshot_date"] == "2026-12-04"
    assert body["brief"]["titulo"] == "Soja estable"
    assert body["texto_telegram"].startswith("*Soja estable*")
    first_message = fake.calls[0].messages[0]
    assert isinstance(first_message, UserMessage)
    assert "futuro DIC26: US$ 358,0/t" in first_message.content
    assert "DISPO" not in first_message.content
    assert "MAY27" not in first_message.content
    async with sessions() as session:
        stored = await session.scalar(text("SELECT count(*) FROM briefs"))
    assert stored == 1


async def test_second_call_same_day_does_not_call_the_llm(
    sessions: Sessions, client: httpx.AsyncClient, fake: FakeProvider
) -> None:
    """Protects quota and consistency; rejects regenerating today's brief on a repeat call."""
    async with sessions.begin() as session:
        await _seed_prices(session)

    first = (await client.get("/brief/daily", headers=AUTH)).json()
    second = (await client.get("/brief/daily", headers=AUTH)).json()

    assert _llm_calls(fake) == 1
    assert second["cached"] is True
    assert second["texto"] == first["texto"]


async def test_force_regenerates_and_keeps_history(
    sessions: Sessions, client: httpx.AsyncClient, fake: FakeProvider
) -> None:
    """Protects ?force=true; rejects ignoring it or overwriting the earlier brief."""
    async with sessions.begin() as session:
        await _seed_prices(session)

    await client.get("/brief/daily", headers=AUTH)
    forced = (await client.get("/brief/daily?force=true", headers=AUTH)).json()

    assert _llm_calls(fake) == 2
    assert forced["cached"] is False
    async with sessions() as session:
        assert await session.scalar(text("SELECT count(*) FROM briefs")) == 2


async def test_no_prices_returns_503_without_calling_the_llm(
    client: httpx.AsyncClient, fake: FakeProvider
) -> None:
    """Protects 'no data, no brief'; rejects an LLM call or a 200 with nothing to report."""
    response = await client.get("/brief/daily", headers=AUTH)

    assert response.status_code == 503
    assert _llm_calls(fake) == 0


async def test_stale_prices_are_reported_as_stale(
    sessions: Sessions, client: httpx.AsyncClient
) -> None:
    """Protects old-data honesty end to end; rejects a stale flag of False for week-old prices."""
    async with sessions.begin() as session:
        await add_precio(session, fecha=date(2026, 11, 27), precio=Decimal(560000))

    body = (await client.get("/brief/daily", headers=AUTH)).json()

    assert body["stale"] is True
    assert "de hace 6 días hábiles" in body["texto"]
