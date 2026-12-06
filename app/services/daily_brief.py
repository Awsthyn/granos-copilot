"""P1 daily market brief: LLM-written comment over a deterministic snapshot.

Flow: snapshot -> LLM (generate_structured) -> guardrail -> at most one retry with the issues
-> template fallback (no LLM) if it still fails. The stale-data notice, the illustrative-data
notice and the sources line are added by code, never left to the LLM.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Brief
from app.llm.base import AssistantMessage, LLMProvider, Message, UserMessage
from app.llm.errors import LLMError, QuotaExceededError
from app.repositories import briefs as briefs_repo
from app.repositories import market as market_repo
from app.services.brief_guardrail import MAX_CHARS, check_brief_text
from app.services.brief_text import (
    escape_markdown_v2,
    format_change,
    format_date,
    format_price,
)
from app.services.market_snapshot import MarketSnapshot, PricePoint, build_snapshot

# Bump on any change to SYSTEM_PROMPT, snapshot_prompt or _retry_prompt: evals report it.
PROMPT_VERSION = "brief-2026-12-06.1"

MAX_LLM_ATTEMPTS = 2  # first try + one retry with the guardrail's issues

TIPO_LABEL = {"pizarra": "Pizarra", "futuro": "Futuros"}


class DailyBrief(BaseModel):
    """What the LLM must return. Constraints here are for the model's output."""

    titulo: str = Field(min_length=1, max_length=120, description="Título corto del informe.")
    bullets: list[str] = Field(
        min_length=3,
        max_length=5,
        description="Entre 3 y 5 puntos breves, uno por idea, con las cifras del snapshot.",
    )
    cierre: str = Field(min_length=1, max_length=200, description="Una sola línea de cierre.")
    cifras_usadas: list[str] = Field(
        description="Cada cifra que aparece en el texto, copiada tal cual (p. ej. '$ 575.000/t')."
    )


SYSTEM_PROMPT = f"""\
Sos un comercial de la mesa de una corredora de granos y le escribís a un productor el \
informe de mercado de la mañana. Español rioplatense (voseo), claro, sin jerga innecesaria.

Reglas obligatorias:
- Usá SOLO las cifras y fechas del snapshot, copiadas exactamente como están escritas. No \
calcules, no redondees distinto, no agregues números nuevos (ni cantidades, ni horas, ni \
porcentajes que no estén).
- No des recomendaciones de compra, venta ni cobertura, ni digas qué conviene hacer. Informás.
- No inventes causas ni noticias: describí solo lo que muestran los datos.
- Entre 3 y 5 bullets y un cierre de una línea. En total, como máximo {MAX_CHARS} caracteres.
- No agregues avisos sobre fuentes, fechas viejas ni datos ilustrativos: el sistema los agrega.
"""


def _describe_point(point: PricePoint) -> str:
    label = "pizarra Rosario" if point.tipo == "pizarra" else f"futuro {point.posicion}"
    change = format_change(point)
    if change and point.fecha_anterior:
        variation = f"variación {change} vs {format_date(point.fecha_anterior)}"
    else:
        variation = "sin dato anterior para comparar"
    return f"  - {label}: {format_price(point)}, dato del {format_date(point.fecha)}, {variation}"


def snapshot_prompt(snapshot: MarketSnapshot) -> str:
    lines = [
        f"Snapshot de mercado (fecha del dato más reciente: {format_date(snapshot.snapshot_date)})."
    ]
    if snapshot.stale:
        lines.append(
            "ATENCIÓN: estos datos no son del último día hábil. No digas 'hoy' ni 'ayer'; "
            "nombrá la fecha de cada dato."
        )
    for grain in snapshot.granos:
        lines.append(f"{grain.nombre}:")
        lines.extend(_describe_point(point) for point in grain.points())
    return "\n".join(lines)


def _retry_prompt(issues: Sequence[str]) -> str:
    listed = "\n".join(f"- {issue}" for issue in issues)
    return (
        "El informe anterior no pasó la verificación automática por estos motivos:\n"
        f"{listed}\nReescribilo cumpliendo todas las reglas y usando solo cifras del snapshot."
    )


def template_brief(snapshot: MarketSnapshot) -> DailyBrief:
    """Fallback brief built from the snapshot alone. Every figure is copied from it."""
    bullets: list[str] = []
    cifras: list[str] = []
    for grain in snapshot.granos:
        parts: list[str] = []
        for point in grain.points():
            label = "pizarra Rosario" if point.tipo == "pizarra" else f"futuro {point.posicion}"
            change = format_change(point)
            price = format_price(point)
            cifras.append(price)
            if change:
                cifras.append(change)
            parts.append(f"{label} {price}" + (f" ({change})" if change else ""))
        bullets.append(f"{grain.nombre}: " + "; ".join(parts))
    # Validation is skipped on purpose: with fewer than 3 grains loaded the template has fewer
    # bullets than the LLM is asked for, and that is still the right fallback content.
    return DailyBrief.model_construct(
        titulo=f"Mercado de granos: datos del {format_date(snapshot.snapshot_date)}",
        bullets=bullets,
        cierre="Informe automático con los precios del día, sin comentario de mercado.",
        cifras_usadas=cifras,
    )


def _notices(snapshot: MarketSnapshot) -> list[str]:
    notices: list[str] = []
    if snapshot.stale:
        notices.append(
            f"⚠️ Ojo: el dato más reciente es del {format_date(snapshot.snapshot_date)}, de hace "
            f"{snapshot.business_days_old} días hábiles. No hay precios más nuevos cargados."
        )
    if snapshot.any_illustrative:
        notices.append(
            "Nota: algunos precios de este informe son ilustrativos (datos ficticios), "
            "no de mercado."
        )
    return notices


def _sources(snapshot: MarketSnapshot) -> str:
    latest: dict[tuple[str, str], date] = {}
    for point in snapshot.points():
        key = (point.tipo, point.fuente)
        latest[key] = max(latest.get(key, point.fecha), point.fecha)
    parts = [
        f"{TIPO_LABEL.get(tipo, tipo)}: {fuente}, dato del {format_date(fecha)}"
        for (tipo, fuente), fecha in sorted(latest.items())
    ]
    return "Fuentes: " + "; ".join(parts) + "."


def render(brief: DailyBrief, snapshot: MarketSnapshot) -> tuple[str, str]:
    """Plain text and Telegram MarkdownV2 text (escaped), with notices and sources."""
    notices = _notices(snapshot)
    sources = _sources(snapshot)
    bullets = [f"• {bullet}" for bullet in brief.bullets]
    plain = "\n".join([brief.titulo, "", *bullets, "", brief.cierre, *notices, "", sources])
    telegram = "\n".join(
        [
            f"*{escape_markdown_v2(brief.titulo)}*",
            "",
            *(escape_markdown_v2(b) for b in bullets),
            "",
            escape_markdown_v2(brief.cierre),
            *(escape_markdown_v2(n) for n in notices),
            "",
            f"_{escape_markdown_v2(sources)}_",
        ]
    )
    return plain, telegram


@dataclass(frozen=True, slots=True)
class BriefResult:
    brief: DailyBrief
    texto: str
    texto_telegram: str
    fallback: bool
    fallback_reason: str | None
    llm_attempts: int


def _check(brief: DailyBrief, snapshot: MarketSnapshot) -> list[str]:
    return list(
        check_brief_text(
            titulo=brief.titulo,
            bullets=brief.bullets,
            cierre=brief.cierre,
            cifras=brief.cifras_usadas,
            snapshot=snapshot,
        ).issues
    )


async def generate_brief(snapshot: MarketSnapshot, llm: LLMProvider) -> BriefResult:
    """LLM brief that passed the guardrail, or the template fallback (fallback=True)."""
    messages: list[Message] = [UserMessage(snapshot_prompt(snapshot))]
    issues: list[str] = []
    attempts = 0
    while attempts < MAX_LLM_ATTEMPTS:
        attempts += 1
        try:
            brief = await llm.generate_structured(messages, SYSTEM_PROMPT, DailyBrief)
        except QuotaExceededError:
            issues = ["cuota del LLM agotada"]
            break  # retrying a quota error only burns more quota
        except LLMError as exc:
            issues = [f"respuesta inválida del LLM ({type(exc).__name__})"]
            messages.append(UserMessage(_retry_prompt(issues)))
            continue
        issues = _check(brief, snapshot)
        if not issues:
            texto, telegram = render(brief, snapshot)
            return BriefResult(brief, texto, telegram, False, None, attempts)
        messages += [AssistantMessage(brief.model_dump_json()), UserMessage(_retry_prompt(issues))]

    fallback = template_brief(snapshot)
    texto, telegram = render(fallback, snapshot)
    return BriefResult(fallback, texto, telegram, True, "; ".join(issues), attempts)


LLMFactory = Callable[[], LLMProvider]


class DailyBriefResponse(BaseModel):
    """What GET /brief/daily returns."""

    brief: DailyBrief
    texto: str
    texto_telegram: str = Field(description="Listo para Telegram con parse_mode=MarkdownV2.")
    fallback: bool
    fallback_reason: str | None
    stale: bool
    snapshot_date: date
    brief_date: date
    cached: bool = Field(description="True si se devolvió el informe ya generado hoy.")


def _response(row: Brief, cached: bool) -> DailyBriefResponse:
    return DailyBriefResponse(
        brief=DailyBrief.model_construct(
            titulo=row.titulo,
            bullets=list(row.bullets),
            cierre=row.cierre,
            cifras_usadas=list(row.cifras_usadas),
        ),
        texto=row.texto,
        texto_telegram=row.texto_telegram,
        fallback=row.fallback,
        fallback_reason=row.fallback_reason,
        stale=row.stale,
        snapshot_date=row.snapshot_date,
        brief_date=row.brief_date,
        cached=cached,
    )


async def get_daily_brief(
    sessions: async_sessionmaker[AsyncSession],
    llm_factory: LLMFactory,
    today: date,
    *,
    force: bool = False,
) -> DailyBriefResponse:
    """Today's brief: the stored one unless `force`, else generate, store and return it.

    Raises NoMarketDataError when there are no prices to report.
    """
    if not force:
        async with sessions() as session:
            existing = await briefs_repo.latest_for_date(session, today)
        if existing is not None:
            return _response(existing, cached=True)

    async with sessions() as session:
        snapshot = build_snapshot(await market_repo.latest_prices(session), today)
    llm = llm_factory()
    result = await generate_brief(snapshot, llm)
    row = Brief(
        brief_date=today,
        snapshot_date=snapshot.snapshot_date,
        titulo=result.brief.titulo,
        bullets=list(result.brief.bullets),
        cierre=result.brief.cierre,
        cifras_usadas=list(result.brief.cifras_usadas),
        texto=result.texto,
        texto_telegram=result.texto_telegram,
        fallback=result.fallback,
        fallback_reason=result.fallback_reason,
        stale=snapshot.stale,
        llm_attempts=result.llm_attempts,
        provider=llm.name,
        model=llm.chat_model,
    )
    async with sessions.begin() as session:
        await briefs_repo.save(session, row)
    return _response(row, cached=False)
