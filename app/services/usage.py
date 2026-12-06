"""Agent feedback and the usage report for the business follow-up meeting (page /uso)."""

from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.extraction.service import extraction_metrics
from app.repositories import briefs as briefs_repo
from app.repositories import usage as repo

Sessions = async_sessionmaker[AsyncSession]
BUSINESS_TZ_NAME = "America/Argentina/Buenos_Aires"
NEGATIVE_LIMIT = 20


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: int = Field(gt=0)
    valor: Literal["positivo", "negativo"]
    comentario: str | None = Field(default=None, max_length=1000)


class UnknownRunError(LookupError):
    pass


async def save_feedback(sessions: Sessions, feedback: Feedback) -> None:
    comentario = (feedback.comentario or "").strip() or None
    async with sessions.begin() as session:
        if not await repo.run_exists(session, feedback.run_id):
            raise UnknownRunError(str(feedback.run_id))
        await repo.upsert_feedback(session, feedback.run_id, feedback.valor, comentario)


async def list_briefs(sessions: Sessions, limit: int) -> list[dict[str, Any]]:
    async with sessions() as session:
        rows = await briefs_repo.list_recent(session, limit)
    return [
        {
            "id": row.id,
            "brief_date": row.brief_date,
            "created_at": row.created_at,
            "titulo": row.titulo,
            "texto": row.texto,
            "fallback": row.fallback,
            "fallback_reason": row.fallback_reason,
            "stale": row.stale,
            "snapshot_date": row.snapshot_date,
        }
        for row in rows
    ]


async def usage_report(sessions: Sessions, *, today: date, dias: int) -> dict[str, Any]:
    since_day = today - timedelta(days=dias - 1)
    # Midnight of `since_day` in Buenos Aires: the same calendar the days are grouped by.
    since = datetime.combine(since_day, time.min, tzinfo=ZoneInfo(BUSINESS_TZ_NAME))
    async with sessions() as session:
        days = await repo.runs_per_day(session, since, BUSINESS_TZ_NAME)
        votes = await repo.feedback_counts(session, since)
        negatives = await repo.negative_feedback(session, since, NEGATIVE_LIMIT)
        features = await repo.usage_by_feature(session, since)
        briefs = await repo.brief_totals(session, since_day)
    positivos, negativos = votes.get("positivo", 0), votes.get("negativo", 0)
    votos = positivos + negativos
    return {
        "desde": since_day,
        "hasta": today,
        "consultas_por_dia": [
            {"fecha": d.fecha, "consultas": d.consultas, "errores": d.errores} for d in days
        ],
        "consultas_total": sum(d.consultas for d in days),
        "feedback": {
            "positivos": positivos,
            "negativos": negativos,
            "porcentaje_positivo": None if votos == 0 else round(100 * positivos / votos, 1),
        },
        "comentarios_negativos": [
            {
                "run_id": n.run_id,
                "fecha": n.fecha,
                "pregunta": n.pregunta,
                "respuesta": n.respuesta,
                "comentario": n.comentario,
            }
            for n in negatives
        ],
        "informes": {"generados": briefs.generados, "fallbacks": briefs.fallbacks},
        "extraccion": await extraction_metrics(sessions),
        "llm_por_feature": [
            {
                "feature": f.feature,
                "llamadas": f.llamadas,
                "errores": f.errores,
                "tokens_entrada": f.tokens_entrada,
                "tokens_salida": f.tokens_salida,
                "latencia_media_ms": None
                if f.latencia_media_ms is None
                else round(f.latencia_media_ms),
            }
            for f in features
        ],
        "notas": [
            "Las respuestas servidas desde la caché de 10 minutos no cuentan como consulta.",
            "Informes: se cuenta el último informe generado de cada día. El envío por Telegram "
            "lo hace n8n y la API no lo registra.",
            "Tokens: los que informa el proveedor; algunas llamadas no los informan.",
        ],
    }
