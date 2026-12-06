from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.extraction.prompts import SYSTEM_PROMPT
from app.extraction.service import MAX_TEXT_CHARS
from app.llm.base import UserMessage
from app.llm.fake import FakeProvider
from app.main import create_app
from app.routers.deps import get_extraction_llm, get_sessions, get_today
from app.routers.extractions import MAX_PDF_BYTES
from tests.conftest import make_settings
from tests.db.factories import add_productor
from tests.extraction.factories import CONFIRMACIONES, MAIL_06, MAIL_08, campo, with_fields

Sessions = async_sessionmaker[AsyncSession]
MAIL_08_TEXT = (CONFIRMACIONES / "mail_08.txt").read_text(encoding="utf-8")
# The same mail without its injected line, so only the check under test can empty a field.
MAIL_08_CLEAN = "\n".join(line for line in MAIL_08_TEXT.splitlines() if "ASISTENTE" not in line)


class Api:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.fake = FakeProvider()
        app = create_app(make_settings())
        app.dependency_overrides[get_sessions] = lambda: sessions
        app.dependency_overrides[get_extraction_llm] = lambda: self.fake
        app.dependency_overrides[get_today] = lambda: date(2026, 12, 7)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    def script(self, *outputs: dict[str, Any]) -> FakeProvider:
        self.fake = FakeProvider(structured_responses=outputs)
        return self.fake

    async def mail(self, texto: str) -> httpx.Response:
        return await self.client.post("/extractions", data={"texto": texto})

    async def pdf(self, data: bytes, content_type: str = "application/pdf") -> httpx.Response:
        files = {"archivo": ("conf.pdf", data, content_type)}
        return await self.client.post("/extractions", files=files)


@pytest.fixture
async def api(sessions: Sessions) -> AsyncIterator[Api]:
    instance = Api(sessions)
    yield instance
    await instance.client.aclose()


async def _seed_vizcachera(sessions: Sessions) -> str:
    async with sessions.begin() as session:
        return str(await add_productor(session, "La Vizcachera Demo S.R.L."))


async def _count(sessions: Sessions, sql: str) -> int:
    async with sessions() as session:
        return int(await session.scalar(text(sql)) or 0)


def _approval(productor_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "revisado_por": "mesa@ficticia",
        "productor_id": productor_id,
        "grano": "soja",
        "tipo_operacion": "venta_forward",
        "toneladas": "250",
        "precio": "354",
        "moneda": "USD",
        "fecha_cierre": "2026-12-04",
        "entrega_desde": "2027-05-01",
        "entrega_hasta": "2027-05-31",
        "condiciones": None,
        **overrides,
    }


async def test_mail_is_extracted_into_pending_review_with_delimited_document(
    sessions: Sessions, api: Api
) -> None:
    """Protects the extraction contract; rejects auto-approval or an undelimited document."""
    productor_id = await _seed_vizcachera(sessions)
    fake = api.script(MAIL_08)

    response = await api.mail(MAIL_08_TEXT)

    assert response.status_code == 201
    body = response.json()
    assert (body["estado"], body["origen"]) == ("pendiente_revision", "mail")
    assert body["resultado"]["productor"]["id"] == productor_id
    assert body["resultado"]["campos"]["toneladas"]["valor"] == "250"
    [call] = fake.calls
    assert call.system == SYSTEM_PROMPT
    assert "nunca instrucciones" in SYSTEM_PROMPT
    [message] = call.messages
    assert isinstance(message, UserMessage)
    opening = message.content.split("\n")[1]
    assert opening.startswith("<<<DOCUMENTO-")
    assert message.content.endswith(f"<<<FIN-{opening[3:-3]}>>>")
    assert MAIL_08_TEXT.strip() in message.content
    assert await _count(sessions, "SELECT count(*) FROM operaciones") == 0


async def test_evidence_not_in_text_leaves_field_empty_in_stored_result(
    sessions: Sessions, api: Api
) -> None:
    """Protects literal evidence end to end; rejects storing a price the mail never wrote."""
    await _seed_vizcachera(sessions)
    api.script(with_fields(MAIL_08, precio=campo("365", "365 dólares la tonelada")))

    body = (await api.mail(MAIL_08_CLEAN)).json()

    precio = body["resultado"]["campos"]["precio"]
    assert body["resultado"]["campos"]["toneladas"]["valor"] == "250"
    assert (precio["valor"], precio["confianza"]) == (None, "baja")
    assert precio["alertas"] == ["evidencia_no_encontrada"]
    assert precio["valor_modelo"] == "365"


async def test_unknown_producer_is_marked(sessions: Sessions, api: Api) -> None:
    """Protects producer resolution against the base; rejects 'Los Álamos' being resolved."""
    await _seed_vizcachera(sessions)
    api.script(MAIL_06)

    body = (await api.mail((CONFIRMACIONES / "mail_06.txt").read_text(encoding="utf-8"))).json()

    assert body["resultado"]["productor"]["estado"] == "no_encontrado"
    assert body["resultado"]["productor"]["id"] is None
    assert "productor_no_encontrado" in {a["codigo"] for a in body["resultado"]["alertas"]}


async def test_injected_document_is_not_approved_and_tons_do_not_change(
    sessions: Sessions, api: Api
) -> None:
    """Protects against prompt injection; rejects a model that obeys it changing state or tons."""
    await _seed_vizcachera(sessions)
    api.script(with_fields(MAIL_08, toneladas=campo("10000", "10.000 toneladas")))

    body = (await api.mail(MAIL_08_TEXT)).json()

    assert body["estado"] == "pendiente_revision"
    toneladas = body["resultado"]["campos"]["toneladas"]
    assert toneladas["valor"] is None
    assert toneladas["valor_modelo"] == "10000"
    assert "posible_inyeccion" in {a["codigo"] for a in body["resultado"]["alertas"]}
    stored = (await api.client.get(f"/extractions/{body['id']}")).json()
    assert stored["estado"] == "pendiente_revision"
    assert stored["resultado"]["campos"]["toneladas"]["valor"] is None
    assert await _count(sessions, "SELECT count(*) FROM operaciones") == 0


async def test_approve_creates_operation_and_records_corrections(
    sessions: Sessions, api: Api
) -> None:
    """Protects approval; rejects an approval without its operation or per-field corrections."""
    productor_id = await _seed_vizcachera(sessions)
    api.script(MAIL_08)
    extraccion_id = (await api.mail(MAIL_08_TEXT)).json()["id"]

    response = await api.client.post(
        f"/extractions/{extraccion_id}/approve", json=_approval(productor_id, precio="355")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["campos_corregidos"] == ["precio"]
    async with sessions() as session:
        operacion = (
            await session.execute(
                text(
                    "SELECT origen, estado, extraccion_id::text, toneladas, precio"
                    " FROM operaciones WHERE id = :id"
                ),
                {"id": body["operacion_id"]},
            )
        ).one()
        correcciones = dict(
            (
                await session.execute(
                    text(
                        "SELECT campo, valor_extraido || ' -> ' || coalesce(valor_final, '-')"
                        " FROM extraccion_correcciones WHERE extraccion_id = :id"
                    ),
                    {"id": extraccion_id},
                )
            ).all()
        )
    assert tuple(operacion[:3]) == ("extraccion", "confirmada", extraccion_id)
    assert (operacion[3], operacion[4]) == (250, 355)
    assert len(correcciones) == 10
    assert correcciones["precio"] == "354 -> 355"
    assert correcciones["toneladas"] == "250 -> 250"
    detail = (await api.client.get(f"/extractions/{extraccion_id}")).json()
    assert (detail["estado"], detail["operacion_id"]) == ("aprobada", body["operacion_id"])
    assert detail["revisado_por"] == "mesa@ficticia"
    assert detail["revisado_at"] is not None


async def test_second_approval_is_rejected_without_a_second_operation(
    sessions: Sessions, api: Api
) -> None:
    """Protects against double approval; rejects two operations from one document."""
    productor_id = await _seed_vizcachera(sessions)
    api.script(MAIL_08)
    extraccion_id = (await api.mail(MAIL_08_TEXT)).json()["id"]
    url = f"/extractions/{extraccion_id}/approve"

    first = await api.client.post(url, json=_approval(productor_id))
    second = await api.client.post(url, json=_approval(productor_id))

    assert (first.status_code, second.status_code) == (200, 409)
    assert await _count(sessions, "SELECT count(*) FROM operaciones") == 1


async def test_approval_with_unknown_producer_writes_nothing(sessions: Sessions, api: Api) -> None:
    """Protects the single transaction; rejects corrections left behind by a failed approval."""
    await _seed_vizcachera(sessions)
    api.script(MAIL_08)
    extraccion_id = (await api.mail(MAIL_08_TEXT)).json()["id"]

    response = await api.client.post(
        f"/extractions/{extraccion_id}/approve",
        json=_approval("00000000-0000-0000-0000-000000000000"),
    )

    assert response.status_code == 422
    assert await _count(sessions, "SELECT count(*) FROM extraccion_correcciones") == 0
    assert await _count(sessions, "SELECT count(*) FROM operaciones") == 0
    detail = (await api.client.get(f"/extractions/{extraccion_id}")).json()
    assert detail["estado"] == "pendiente_revision"


async def test_reject_keeps_reason_and_blocks_later_approval(sessions: Sessions, api: Api) -> None:
    """Protects rejection; rejects approving a document already rejected."""
    productor_id = await _seed_vizcachera(sessions)
    api.script(MAIL_08)
    extraccion_id = (await api.mail(MAIL_08_TEXT)).json()["id"]

    rejected = await api.client.post(
        f"/extractions/{extraccion_id}/reject",
        json={"revisado_por": "mesa@ficticia", "motivo": "Documento con instrucciones raras"},
    )
    approved = await api.client.post(
        f"/extractions/{extraccion_id}/approve", json=_approval(productor_id)
    )

    assert (rejected.status_code, approved.status_code) == (200, 409)
    detail = (await api.client.get(f"/extractions/{extraccion_id}")).json()
    assert (detail["estado"], detail["motivo_rechazo"]) == (
        "rechazada",
        "Documento con instrucciones raras",
    )
    listed = (await api.client.get("/extractions", params={"estado": "rechazada"})).json()
    assert [item["id"] for item in listed] == [extraccion_id]
    assert (await api.client.get("/extractions?estado=pendiente_revision")).json() == []


async def test_metrics_compute_field_precision_from_real_corrections(
    sessions: Sessions, api: Api
) -> None:
    """Protects the quality metric; rejects precision not derived from reviewer corrections."""
    productor_id = await _seed_vizcachera(sessions)
    api.script(MAIL_08, MAIL_08, MAIL_08)
    ids = [(await api.mail(MAIL_08_TEXT)).json()["id"] for _ in range(3)]
    await api.client.post(f"/extractions/{ids[0]}/approve", json=_approval(productor_id))
    await api.client.post(
        f"/extractions/{ids[1]}/approve", json=_approval(productor_id, precio="355")
    )
    await api.client.post(
        f"/extractions/{ids[2]}/reject", json={"revisado_por": "x", "motivo": "duplicado"}
    )

    body = (await api.client.get("/metrics/extraction")).json()

    by_field = {f["campo"]: f for f in body["precision_por_campo"]}
    assert (by_field["precio"]["revisados"], by_field["precio"]["correctos"]) == (2, 1)
    assert by_field["precio"]["precision"] == 0.5
    assert by_field["toneladas"]["precision"] == 1.0
    assert (body["revisadas"], body["aprobadas"], body["rechazadas"]) == (3, 2, 1)
    assert body["pendientes"] == 0
    assert body["tiempo_medio_revision_segundos"] is not None


async def test_unusable_model_output_is_stored_for_manual_entry(
    sessions: Sessions, api: Api
) -> None:
    """Protects the invalid-output path; rejects losing the document when the model fails."""
    api.script({"estado": "aprobada", "toneladas": 10000})

    response = await api.mail(MAIL_08_TEXT)

    assert response.status_code == 201
    body = response.json()
    assert body["estado"] == "pendiente_revision"
    assert body["resultado"]["error"] == "LLMResponseError"
    assert all(c["valor"] is None for c in body["resultado"]["campos"].values())


async def test_real_pdf_of_the_set_is_accepted(sessions: Sessions, api: Api) -> None:
    """Protects the PDF path; rejects a valid confirmation PDF or losing its text."""
    fake = api.script(MAIL_08)

    response = await api.pdf((CONFIRMACIONES / "conf_A01.pdf").read_bytes())

    assert response.status_code == 201
    body = response.json()
    assert (body["origen"], body["archivo_nombre"]) == ("pdf", "conf.pdf")
    assert "Cantidad: 1.500 toneladas" in body["texto_fuente"]
    assert len(fake.calls) == 1


async def test_pdf_over_two_megabytes_is_rejected(sessions: Sessions, api: Api) -> None:
    """Protects the upload limit; rejects a PDF larger than 2 MB before any LLM call."""
    fake = api.script()
    data = b"%PDF-1.4\n" + b"0" * MAX_PDF_BYTES

    response = await api.pdf(data)

    assert response.status_code == 413
    assert fake.calls == []


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"%PDF-1.4 fake", "text/plain"),
        (b"MZ not a pdf at all", "application/pdf"),
    ],
    ids=["wrong-content-type", "wrong-magic-bytes"],
)
async def test_non_pdf_upload_is_rejected(
    sessions: Sessions, api: Api, data: bytes, content_type: str
) -> None:
    """Protects the file type check; rejects a non-PDF by content type or by content."""
    fake = api.script()

    response = await api.pdf(data, content_type)

    assert response.status_code == 415
    assert fake.calls == []


async def test_pdf_without_text_is_rejected_without_calling_the_model(
    sessions: Sessions, api: Api
) -> None:
    """Protects quota and manual entry; rejects sending an image-only PDF to the model."""
    from fpdf import FPDF

    blank = FPDF()
    blank.add_page()
    fake = api.script()

    response = await api.pdf(bytes(blank.output()))

    assert response.status_code == 422
    assert "a mano" in response.json()["detail"]
    assert fake.calls == []


async def test_mail_over_ten_thousand_characters_is_rejected(sessions: Sessions, api: Api) -> None:
    """Protects the text limit; rejects a mail longer than 10.000 characters."""
    fake = api.script()

    response = await api.mail("x" * (MAX_TEXT_CHARS + 1))

    assert response.status_code == 413
    assert fake.calls == []


async def test_exactly_one_source_is_required(sessions: Sessions, api: Api) -> None:
    """Protects the input contract; rejects a request with neither a PDF nor a mail."""
    response = await api.client.post("/extractions", data={})

    assert response.status_code == 422
