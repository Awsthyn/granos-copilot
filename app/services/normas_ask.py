"""RAG over the regulations: retrieve, answer only from the passages, verify every citation.

The answer is produced as a sequence of events (the router sends them as SSE):

    sources    the retrieved passages (above the score floor)
    token*     answer fragments; invalid citations are already removed
    citations  valid and discarded citations, plus `texto_verificado`, the final text
    done

or a single `error` event: `no_results` (nothing above the floor; the LLM is not called),
`quota` (provider quota exhausted) or `llm_error`. Clients must show `texto_verificado` as the
final answer: when no valid citation survives, it is replaced by the "not found" message.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import LLMProvider, UserMessage
from app.llm.errors import LLMError, QuotaExceededError
from app.services.normas_citations import Cita, CitationFilter
from app.services.normas_search import (
    DEFAULT_K,
    NOT_FOUND_MESSAGE,
    Pasaje,
    search_normas,
)

SYSTEM_PROMPT = """\
Sos el asistente de normas de una corredora de granos (ficticia). Respondés preguntas sobre \
normas de calidad y comercialización de granos y reglamentos de futuros usando SOLO los \
pasajes que te paso.

Reglas:
- Usá únicamente información de los pasajes. Si no alcanzan para responder, decí \
"No encontré eso en las normas cargadas." y nada más.
- Cada afirmación termina con su cita entre corchetes. Cada pasaje trae la cita lista para \
copiar, por ejemplo [Norma XVII Soja, 3, p. 2]: copiala tal cual y, si el pasaje abarca \
varias páginas, poné la página donde está el dato.
- No des recomendaciones de compra, venta ni cobertura: informás, no aconsejás.
- No des valores numéricos de tablas de mermas ni hagas cuentas: eso lo calcula la \
herramienta de mermas con la tabla oficial cargada. Podés explicar el criterio que describe \
la norma.
- Respondé en español rioplatense, breve (máximo 150 palabras), sin inventar datos.\
"""

QUOTA_MESSAGE = "Se agotó la cuota del proveedor de IA. Probá de nuevo en unos minutos."
LLM_ERROR_MESSAGE = "El proveedor de IA falló al responder. Probá de nuevo."


@dataclass(frozen=True, slots=True)
class AskEvent:
    event: str
    data: dict[str, Any]


def _passage_block(index: int, pasaje: Pasaje) -> str:
    if pasaje.pagina_desde == pasaje.pagina_hasta:
        cita = f"[{pasaje.cita}, {pasaje.seccion}, p. {pasaje.pagina_desde}]"
    else:
        cita = (
            f"[{pasaje.cita}, {pasaje.seccion}, p. N] con N entre "
            f"{pasaje.pagina_desde} y {pasaje.pagina_hasta}"
        )
    return f"Pasaje {index} — citar como: {cita}\n{pasaje.texto}"


def build_prompt(pregunta: str, pasajes: list[Pasaje]) -> str:
    blocks = "\n\n---\n\n".join(_passage_block(i, p) for i, p in enumerate(pasajes, start=1))
    return f"{blocks}\n\n---\n\nPregunta: {pregunta}"


def _source(pasaje: Pasaje) -> dict[str, Any]:
    return pasaje.model_dump(exclude={"texto"})


def _cita(cita: Cita) -> dict[str, Any]:
    return {"texto": cita.texto, "chunk_id": cita.chunk_id}


async def ask_normas(
    sessions: async_sessionmaker[AsyncSession],
    llm: LLMProvider,
    pregunta: str,
    grano: str | None = None,
    k: int = DEFAULT_K,
) -> AsyncIterator[AskEvent]:
    try:
        result = await search_normas(sessions, llm, pregunta, grano=grano, k=k)
    except QuotaExceededError:
        yield AskEvent("error", {"code": "quota", "message": QUOTA_MESSAGE})
        return
    except LLMError:
        yield AskEvent("error", {"code": "llm_error", "message": LLM_ERROR_MESSAGE})
        return
    if not result.encontrado:
        yield AskEvent(
            "error",
            {"code": "no_results", "message": NOT_FOUND_MESSAGE, "mejor_score": result.mejor_score},
        )
        return

    yield AskEvent("sources", {"pasajes": [_source(p) for p in result.pasajes]})
    citation_filter = CitationFilter(result.pasajes)
    messages = [UserMessage(build_prompt(pregunta, result.pasajes))]
    try:
        async for fragment in llm.stream(messages, system=SYSTEM_PROMPT):
            if text := citation_filter.feed(fragment):
                yield AskEvent("token", {"texto": text})
        if text := citation_filter.flush():
            yield AskEvent("token", {"texto": text})
    except QuotaExceededError:
        yield AskEvent("error", {"code": "quota", "message": QUOTA_MESSAGE})
        return
    except LLMError:
        yield AskEvent("error", {"code": "llm_error", "message": LLM_ERROR_MESSAGE})
        return

    respaldada = bool(citation_filter.validas)
    yield AskEvent(
        "citations",
        {
            "validas": [_cita(c) for c in citation_filter.validas],
            "descartadas": [_cita(c) for c in citation_filter.descartadas],
            "respaldada": respaldada,
            "texto_verificado": citation_filter.text if respaldada else NOT_FOUND_MESSAGE,
        },
    )
    yield AskEvent("done", {})
