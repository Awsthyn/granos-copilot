"""P3 end to end: extract a confirmation, validate it, keep it for review; approve or reject.

Nothing is approved automatically (ADR-003): every extraction is created in
`pendiente_revision`, whatever the document or the model say. Approving writes the operation
and one correction row per field in a single transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.domain_config import RangosConfig
from app.db.models import Extraccion
from app.extraction.prompts import PROMPT_VERSION, SYSTEM_PROMPT, new_delimiter, user_message
from app.extraction.schema import CAMPOS, Alerta, ConfirmacionExtraida, ResultadoExtraccion
from app.extraction.validation import (
    canonical_decimal,
    check_document,
    check_fields,
    empty_fields,
    normalize_space,
)
from app.llm.base import LLMProvider, UserMessage
from app.llm.errors import LLMResponseError
from app.repositories import extracciones as repo
from app.repositories.agent_data import find_productores

Sessions = async_sessionmaker[AsyncSession]

MAX_TEXT_CHARS = 10_000
UNUSABLE_OUTPUT = (
    "El modelo devolvió una respuesta que no respeta el formato; cargá los datos a mano."
)


class ExtractionNotFoundError(LookupError):
    pass


class ExtractionNotPendingError(RuntimeError):
    def __init__(self, estado: str) -> None:
        super().__init__(f"la extracción ya está {estado}")
        self.estado = estado


class UnknownProductorError(ValueError):
    pass


# --- extract -------------------------------------------------------------------------------


async def extract_document(
    texto: str,
    *,
    origen: Literal["pdf", "mail"],
    archivo_nombre: str | None,
    sessions: Sessions,
    llm: LLMProvider,
    rangos: RangosConfig,
    today: date,
    pdf: bytes | None = None,
) -> Extraccion:
    """One LLM call, then the deterministic checks. Quota and provider errors propagate (the
    caller retries later); an unusable model answer is stored empty for manual entry. The PDF,
    if any, is kept until the review decision (ADR-013)."""
    error: str | None = None
    try:
        extraida = await llm.generate_structured(
            [UserMessage(user_message(texto, new_delimiter(), fecha_recepcion=today))],
            SYSTEM_PROMPT,
            ConfirmacionExtraida,
        )
        fields = check_fields(extraida, texto)
    except LLMResponseError:
        fields = empty_fields()
        fields.alertas.append(
            Alerta(codigo="extraccion_fallida", campo=None, mensaje=UNUSABLE_OUTPUT)
        )
        error = "LLMResponseError"

    nombre = fields.campos["productor"].valor
    async with sessions() as session:
        candidatos = await find_productores(session, nombre) if nombre else []
    resultado = check_document(
        fields, candidatos=candidatos, rangos=rangos, today=today, error=error
    )
    async with sessions.begin() as session:
        row = await repo.insert_extraccion(
            session,
            origen=origen,
            archivo_nombre=archivo_nombre,
            texto_fuente=texto,
            resultado_json=resultado.model_dump(mode="json"),
            prompt_version=PROMPT_VERSION,
            provider=llm.name,
            model=llm.chat_model,
        )
        if pdf is not None:
            await repo.insert_archivo(session, row.id, pdf, "application/pdf")
        return row


async def list_extractions(sessions: Sessions, estado: str | None, limit: int) -> list[Extraccion]:
    async with sessions() as session:
        return await repo.list_extracciones(session, estado, limit)


async def get_extraction(sessions: Sessions, extraccion_id: uuid.UUID) -> Extraccion:
    async with sessions() as session:
        row = await repo.get_extraccion(session, extraccion_id)
    if row is None:
        raise ExtractionNotFoundError(str(extraccion_id))
    return row


async def has_pdf(sessions: Sessions, extraccion_id: uuid.UUID) -> bool:
    async with sessions() as session:
        return await repo.has_archivo(session, extraccion_id)


async def get_pdf(sessions: Sessions, extraccion_id: uuid.UUID) -> bytes:
    """The original PDF while the extraction is pending; afterwards it no longer exists."""
    async with sessions() as session:
        archivo = await repo.get_archivo(session, extraccion_id)
    if archivo is None:
        raise ExtractionNotFoundError(str(extraccion_id))
    return archivo.contenido


# --- review --------------------------------------------------------------------------------


class Aprobacion(BaseModel):
    """The values the reviewer approves: these, not the extracted ones, become the operation."""

    model_config = ConfigDict(extra="forbid")

    revisado_por: str = Field(min_length=1, max_length=120)
    productor_id: uuid.UUID
    grano: Literal["soja", "maiz", "trigo", "girasol"]
    tipo_operacion: Literal["venta_disponible", "venta_forward", "a_fijar"]
    toneladas: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    precio: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    moneda: Literal["ARS", "USD"]
    fecha_cierre: date
    entrega_desde: date
    entrega_hasta: date
    condiciones: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _consistent(self) -> "Aprobacion":
        if self.precio is None and self.tipo_operacion != "a_fijar":
            raise ValueError("precio es obligatorio salvo en operaciones a fijar")
        if self.entrega_hasta < self.entrega_desde:
            raise ValueError("entrega_hasta no puede ser anterior a entrega_desde")
        return self


class Rechazo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revisado_por: str = Field(min_length=1, max_length=120)
    motivo: str = Field(min_length=1, max_length=1000)


@dataclass(frozen=True, slots=True)
class Approved:
    operacion_id: uuid.UUID
    campos_corregidos: list[str]


def extracted_value(resultado: ResultadoExtraccion, campo: str) -> str | None:
    """What the reviewer was shown, in the canonical form corrections are compared in."""
    if campo == "productor":
        return None if resultado.productor.id is None else str(resultado.productor.id)
    return resultado.campos[campo].valor


def final_value(aprobacion: Aprobacion, campo: str) -> str | None:
    value: Any = aprobacion.productor_id if campo == "productor" else getattr(aprobacion, campo)
    if value is None:
        return None
    if isinstance(value, Decimal):
        return canonical_decimal(value)
    if isinstance(value, date):
        return value.isoformat()
    if campo == "condiciones":
        return normalize_space(str(value)) or None
    return str(value)


async def _pending(session: AsyncSession, extraccion_id: uuid.UUID) -> Extraccion:
    row = await repo.get_extraccion(session, extraccion_id, for_update=True)
    if row is None:
        raise ExtractionNotFoundError(str(extraccion_id))
    if row.estado != "pendiente_revision":
        raise ExtractionNotPendingError(row.estado)
    return row


async def approve_extraction(
    sessions: Sessions, extraccion_id: uuid.UUID, aprobacion: Aprobacion
) -> Approved:
    """Operation + corrections + state change, all or nothing. The row lock makes a second
    concurrent approval wait and then fail as not pending (no duplicate operation)."""
    async with sessions.begin() as session:
        row = await _pending(session, extraccion_id)
        if not await repo.productor_exists(session, aprobacion.productor_id):
            raise UnknownProductorError(str(aprobacion.productor_id))
        operacion_id = await repo.insert_operacion(
            session,
            extraccion_id=row.id,
            productor_id=aprobacion.productor_id,
            grano=aprobacion.grano,
            tipo=aprobacion.tipo_operacion,
            toneladas=aprobacion.toneladas,
            precio=aprobacion.precio,
            moneda=aprobacion.moneda,
            fecha_operacion=aprobacion.fecha_cierre,
            fecha_entrega_desde=aprobacion.entrega_desde,
            fecha_entrega_hasta=aprobacion.entrega_hasta,
        )
        resultado = ResultadoExtraccion.model_validate(row.resultado_json)
        valores = [
            (campo, extracted_value(resultado, campo), final_value(aprobacion, campo))
            for campo in CAMPOS
        ]
        await repo.insert_correcciones(session, row.id, valores)
        await repo.delete_archivo(session, row.id)
        row.estado = "aprobada"
        row.revisado_por = aprobacion.revisado_por
        row.revisado_at = func.now()  # pyright: ignore[reportAttributeAccessIssue]
        row.operacion_id = operacion_id
    return Approved(operacion_id, [campo for campo, a, b in valores if a != b])


async def reject_extraction(sessions: Sessions, extraccion_id: uuid.UUID, rechazo: Rechazo) -> None:
    async with sessions.begin() as session:
        row = await _pending(session, extraccion_id)
        await repo.delete_archivo(session, row.id)
        row.estado = "rechazada"
        row.revisado_por = rechazo.revisado_por
        row.motivo_rechazo = rechazo.motivo
        row.revisado_at = func.now()  # pyright: ignore[reportAttributeAccessIssue]


# --- metrics -------------------------------------------------------------------------------


async def extraction_metrics(sessions: Sessions) -> dict[str, Any]:
    async with sessions() as session:
        fields = await repo.field_precision(session)
        totals = await repo.review_totals(session)
    return {
        "precision_por_campo": [
            {
                "campo": f.campo,
                "revisados": f.revisados,
                "correctos": f.correctos,
                "precision": round(f.correctos / f.revisados, 3),
            }
            for f in fields
        ],
        "revisadas": totals.aprobadas + totals.rechazadas,
        "aprobadas": totals.aprobadas,
        "rechazadas": totals.rechazadas,
        "pendientes": totals.pendientes,
        "tiempo_medio_revision_segundos": (
            None if totals.segundos_medios is None else round(totals.segundos_medios, 1)
        ),
        "nota": (
            "La precisión sale de las extracciones aprobadas: un campo es correcto si quien "
            "revisó no lo cambió. El tiempo de revisión es desde la carga hasta la decisión, "
            "no el tiempo activo de la persona."
        ),
    }
