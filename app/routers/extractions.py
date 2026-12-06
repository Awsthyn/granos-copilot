"""P3: sales confirmations from PDF or e-mail, extracted for human review, and their metrics."""

import asyncio
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.domain_config import DomainConfig
from app.db.models import Extraccion
from app.extraction.pdf_text import PdfTextError, pdf_to_text
from app.extraction.service import (
    MAX_TEXT_CHARS,
    Aprobacion,
    ExtractionNotFoundError,
    ExtractionNotPendingError,
    Rechazo,
    UnknownProductorError,
    approve_extraction,
    extract_document,
    extraction_metrics,
    get_extraction,
    get_pdf,
    has_pdf,
    list_extractions,
    reject_extraction,
)
from app.llm.base import LLMProvider
from app.llm.errors import LLMError, QuotaExceededError
from app.routers.deps import (
    enforce_agent_rate_limit,
    get_domain_config_dep,
    get_extraction_llm,
    get_sessions,
    get_today,
)

router = APIRouter(tags=["extractions"])

Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)]
Estado = Literal["pendiente_revision", "aprobada", "rechazada"]

MAX_PDF_BYTES = 2 * 1024 * 1024
PDF_CONTENT_TYPE = "application/pdf"


class ExtraccionResumen(BaseModel):
    id: uuid.UUID
    created_at: datetime
    origen: str
    archivo_nombre: str | None
    estado: str
    productor: str | None
    alertas: int


class ExtraccionDetalle(BaseModel):
    id: uuid.UUID
    created_at: datetime
    origen: str
    archivo_nombre: str | None
    estado: str
    texto_fuente: str
    resultado: dict[str, Any]
    revisado_por: str | None
    revisado_at: datetime | None
    motivo_rechazo: str | None
    operacion_id: uuid.UUID | None
    prompt_version: str
    provider: str
    model: str
    tiene_pdf: bool  # the original PDF is served at /extractions/{id}/pdf until review


class Aprobada(BaseModel):
    id: uuid.UUID
    estado: Literal["aprobada"] = "aprobada"
    operacion_id: uuid.UUID
    campos_corregidos: list[str]


class Rechazada(BaseModel):
    id: uuid.UUID
    estado: Literal["rechazada"] = "rechazada"


def _detalle(row: Extraccion, tiene_pdf: bool) -> ExtraccionDetalle:
    return ExtraccionDetalle(
        id=row.id,
        created_at=row.created_at,
        origen=row.origen,
        archivo_nombre=row.archivo_nombre,
        estado=row.estado,
        texto_fuente=row.texto_fuente,
        resultado=row.resultado_json,
        revisado_por=row.revisado_por,
        revisado_at=row.revisado_at,
        motivo_rechazo=row.motivo_rechazo,
        operacion_id=row.operacion_id,
        prompt_version=row.prompt_version,
        provider=row.provider,
        model=row.model,
        tiene_pdf=tiene_pdf,
    )


def _resumen(row: Extraccion) -> ExtraccionResumen:
    resultado = row.resultado_json
    productor = resultado.get("productor", {}).get("razon_social") or (
        resultado.get("campos", {}).get("productor", {}).get("valor")
    )
    return ExtraccionResumen(
        id=row.id,
        created_at=row.created_at,
        origen=row.origen,
        archivo_nombre=row.archivo_nombre,
        estado=row.estado,
        productor=productor,
        alertas=len(resultado.get("alertas", [])),
    )


async def _read_pdf(archivo: UploadFile) -> tuple[str, bytes]:
    data = await archivo.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "el PDF supera los 2 MB")
    if archivo.content_type != PDF_CONTENT_TYPE or not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "solo se aceptan archivos PDF")
    try:
        return await asyncio.to_thread(pdf_to_text, data), data
    except PdfTextError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


@router.post(
    "/extractions",
    status_code=status.HTTP_201_CREATED,
    summary="Extract a sales confirmation (PDF or e-mail text) for human review",
    dependencies=[Depends(enforce_agent_rate_limit)],
)
async def create_extraction(
    sessions: Sessions,
    llm: Annotated[LLMProvider, Depends(get_extraction_llm)],
    domain: Annotated[DomainConfig, Depends(get_domain_config_dep)],
    today: Annotated[date, Depends(get_today)],
    archivo: Annotated[UploadFile | None, File(description="PDF de hasta 2 MB")] = None,
    texto: Annotated[str | None, Form(description="Texto de un mail")] = None,
) -> ExtraccionDetalle:
    """Multipart with exactly one of `archivo` (PDF, 2 MB max) or `texto` (10.000 characters
    max). The result is always `pendiente_revision`. 413 too large, 415 not a PDF, 422 no
    readable text, 429 quota, 502 provider error."""
    if (archivo is None) == (texto is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "mandá un PDF en 'archivo' o un mail en 'texto'"
        )
    pdf: bytes | None = None
    if archivo is not None:
        source, pdf = await _read_pdf(archivo)
        origen, nombre = "pdf", archivo.filename
    else:
        assert texto is not None
        source, origen, nombre = texto.replace("\r\n", "\n").strip(), "mail", None
        if not source:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "el texto está vacío")
    if len(source) > MAX_TEXT_CHARS:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"el texto supera los {MAX_TEXT_CHARS} caracteres",
        )
    try:
        row = await extract_document(
            source,
            origen=origen,
            archivo_nombre=nombre,
            sessions=sessions,
            llm=llm,
            rangos=domain.rangos,
            today=today,
            pdf=pdf,
        )
    except QuotaExceededError:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "se agotó la cuota del proveedor de IA; probá en unos minutos",
        ) from None
    except LLMError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "el proveedor de IA falló; probá de nuevo"
        ) from None
    return _detalle(row, tiene_pdf=pdf is not None)


@router.get("/extractions", summary="List extractions, newest first")
async def list_all(
    sessions: Sessions,
    estado: Estado | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ExtraccionResumen]:
    return [_resumen(row) for row in await list_extractions(sessions, estado, limit)]


@router.get("/extractions/{extraccion_id}", summary="One extraction with its source text")
async def get_one(sessions: Sessions, extraccion_id: uuid.UUID) -> ExtraccionDetalle:
    try:
        row = await get_extraction(sessions, extraccion_id)
    except ExtractionNotFoundError as exc:
        raise _review_error(exc) from None
    return _detalle(row, tiene_pdf=await has_pdf(sessions, extraccion_id))


@router.get(
    "/extractions/{extraccion_id}/pdf",
    summary="The original PDF, only while the extraction waits for review",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def get_original_pdf(sessions: Sessions, extraccion_id: uuid.UUID) -> Response:
    """404 for mails, and for PDFs already approved or rejected (the file is deleted then)."""
    try:
        data = await get_pdf(sessions, extraccion_id)
    except ExtractionNotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "no hay PDF guardado para esa extracción"
        ) from None
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline", "Cache-Control": "no-store"},
    )


def _review_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ExtractionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "no existe esa extracción")
    if isinstance(exc, ExtractionNotPendingError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "el productor no existe")


@router.post("/extractions/{extraccion_id}/approve", summary="Approve with the final values")
async def approve(sessions: Sessions, extraccion_id: uuid.UUID, body: Aprobacion) -> Aprobada:
    """Creates the operation (origen=extraccion) and one correction row per field, in one
    transaction. 409 if the extraction was already approved or rejected."""
    try:
        approved = await approve_extraction(sessions, extraccion_id, body)
    except (ExtractionNotFoundError, ExtractionNotPendingError, UnknownProductorError) as exc:
        raise _review_error(exc) from None
    return Aprobada(
        id=extraccion_id,
        operacion_id=approved.operacion_id,
        campos_corregidos=approved.campos_corregidos,
    )


@router.post("/extractions/{extraccion_id}/reject", summary="Reject with a reason")
async def reject(sessions: Sessions, extraccion_id: uuid.UUID, body: Rechazo) -> Rechazada:
    try:
        await reject_extraction(sessions, extraccion_id, body)
    except (ExtractionNotFoundError, ExtractionNotPendingError) as exc:
        raise _review_error(exc) from None
    return Rechazada(id=extraccion_id)


@router.get("/metrics/extraction", summary="Field precision from real review corrections")
async def metrics(sessions: Sessions) -> dict[str, Any]:
    return await extraction_metrics(sessions)
