from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.db.factories import add_productor
from tests.db.test_extraction_endpoint import Api
from tests.extraction.factories import CONFIRMACIONES, MAIL_08

Sessions = async_sessionmaker[AsyncSession]
PDF = (CONFIRMACIONES / "conf_A01.pdf").read_bytes()


@pytest.fixture
async def api(sessions: Sessions) -> AsyncIterator[Api]:
    instance = Api(sessions)
    yield instance
    await instance.client.aclose()


async def _approve(api: Api, extraccion_id: str, productor_id: str) -> int:
    response = await api.client.post(
        f"/extractions/{extraccion_id}/approve",
        json={
            "revisado_por": "mesa@ficticia",
            "productor_id": productor_id,
            "grano": "soja",
            "tipo_operacion": "venta_forward",
            "toneladas": "1500",
            "precio": "352",
            "moneda": "USD",
            "fecha_cierre": "2026-12-02",
            "entrega_desde": "2027-05-01",
            "entrega_hasta": "2027-05-31",
        },
    )
    return response.status_code


async def test_pending_pdf_is_served_for_review(sessions: Sessions, api: Api) -> None:
    """Protects the reviewer's view of the original; rejects a pending PDF that cannot be seen."""
    api.script(MAIL_08)
    body = (await api.pdf(PDF)).json()

    response = await api.client.get(f"/extractions/{body['id']}/pdf")

    assert body["tiene_pdf"] is True
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == PDF


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_pdf_is_deleted_once_reviewed(sessions: Sessions, api: Api, decision: str) -> None:
    """Protects storage limits (ADR-013); rejects a PDF kept after approval or rejection."""
    async with sessions.begin() as session:
        productor_id = str(await add_productor(session, "La Vizcachera Demo S.R.L."))
    api.script(MAIL_08)
    extraccion_id = (await api.pdf(PDF)).json()["id"]

    if decision == "approve":
        status = await _approve(api, extraccion_id, productor_id)
    else:
        status = (
            await api.client.post(
                f"/extractions/{extraccion_id}/reject",
                json={"revisado_por": "mesa@ficticia", "motivo": "duplicado"},
            )
        ).status_code

    assert status == 200
    assert (await api.client.get(f"/extractions/{extraccion_id}/pdf")).status_code == 404
    detail = (await api.client.get(f"/extractions/{extraccion_id}")).json()
    assert detail["tiene_pdf"] is False
    async with sessions() as session:
        assert await session.scalar(text("SELECT count(*) FROM extraccion_archivos")) == 0


async def test_mail_has_no_pdf(sessions: Sessions, api: Api) -> None:
    """Protects the PDF endpoint; rejects serving something for a mail extraction."""
    api.script(MAIL_08)
    body = (await api.mail("Te confirmo 250 tn de soja forward")).json()

    assert body["tiene_pdf"] is False
    assert (await api.client.get(f"/extractions/{body['id']}/pdf")).status_code == 404
