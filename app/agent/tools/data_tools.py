"""Tools over stored data: prices, a producer's sold position, crop estimates, regulations."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.tools.base import AgentTool, ToolContext, ToolError, ToolInput, ToolOutput
from app.db.session import read_only_session
from app.repositories import agent_data as repo
from app.services.normas_search import search_normas as run_search

Grano = Literal["soja", "maiz", "trigo", "girasol"]

# --- get_prices ----------------------------------------------------------------------------


class GetPricesInput(ToolInput):
    grano: Grano = Field(description="Grano.")
    tipo: Literal["pizarra", "futuro"] | None = Field(
        default=None, description="pizarra (disponible, ARS/t) o futuro (USD/t). Vacío: ambos."
    )
    fecha: date | None = Field(
        default=None, description="Fecha AAAA-MM-DD. Vacío: el último dato guardado."
    )


class Precio(BaseModel):
    tipo: str
    plaza: str
    posicion: str | None
    fecha: date
    precio: Decimal
    moneda: str
    es_ilustrativo: bool


class GetPricesOutput(ToolOutput):
    grano: str
    precios: list[Precio]
    mensaje: str | None = None


async def get_prices(ctx: ToolContext, args: GetPricesInput) -> GetPricesOutput:
    async with read_only_session(ctx.readonly_sessions) as session:
        if args.fecha is None:
            rows = await repo.latest_prices(session, args.grano, args.tipo)
            previous = None
        else:
            rows = await repo.prices_on(session, args.grano, args.fecha, args.tipo)
            previous = (
                None
                if rows
                else await repo.previous_price_date(session, args.grano, args.fecha, args.tipo)
            )
    mensaje = None
    if not rows:
        mensaje = f"No hay precios guardados de {args.grano}" + (
            f" para el {args.fecha.isoformat()}" if args.fecha else ""
        )
        if previous is not None:
            mensaje += f"; el dato anterior disponible es del {previous.isoformat()}"
        mensaje += "."
    fuentes = sorted(
        {
            f"{r.fuente}, precio del {r.fecha.isoformat()}"
            + (" (DATO ILUSTRATIVO)" if r.es_ilustrativo else "")
            for r in rows
        }
    )
    return GetPricesOutput(
        grano=args.grano,
        precios=[
            Precio(
                tipo=r.tipo,
                plaza=r.plaza,
                posicion=r.posicion,
                fecha=r.fecha,
                precio=r.precio,
                moneda=r.moneda,
                es_ilustrativo=r.es_ilustrativo,
            )
            for r in rows
        ],
        mensaje=mensaje,
        fuentes=fuentes,
    )


GET_PRICES = AgentTool(
    name="get_prices",
    description=(
        "Precios guardados de un grano: pizarra Rosario (disponible, ARS/t) y ajustes de "
        "futuros (USD/t por posición). Sin fecha devuelve el último dato; cada precio trae su "
        "fecha y si es ilustrativo. No hay precios en tiempo real ni pronósticos."
    ),
    etiqueta="consultando precios...",
    input_model=GetPricesInput,
    output_model=GetPricesOutput,
    run=get_prices,
)

# --- get_position --------------------------------------------------------------------------

DEMO_SOURCE = "Cartera de la corredora: operaciones registradas (DATOS FICTICIOS de demostración)"


class GetPositionInput(ToolInput):
    productor: str = Field(
        min_length=2, max_length=120, description="Nombre o parte del nombre del productor."
    )
    grano: Grano | None = Field(default=None, description="Filtrar por grano. Vacío: todos.")


class Candidato(BaseModel):
    id: uuid.UUID
    razon_social: str
    localidad: str
    provincia: str


class Posicion(BaseModel):
    grano: str
    tipo: str
    operaciones: int
    toneladas_vendidas: Decimal
    toneladas_entregadas: Decimal
    toneladas_pendientes: Decimal


class GetPositionOutput(ToolOutput):
    estado: Literal["encontrado", "ambiguo", "no_encontrado"]
    productor: Candidato | None = None
    candidatos: list[Candidato] = Field(
        default_factory=list[Candidato],
        description="Si estado es 'ambiguo': preguntale al usuario cuál es. Nunca elijas vos.",
    )
    posiciones: list[Posicion] = Field(default_factory=list[Posicion])
    datos_ficticios: bool = True


def _candidato(c: repo.ProductorCandidate) -> Candidato:
    return Candidato(
        id=c.id, razon_social=c.razon_social, localidad=c.localidad, provincia=c.provincia
    )


def resolve_candidates(
    candidates: list[repo.ProductorCandidate],
) -> repo.ProductorCandidate | None:
    """The one producer the name designates, or None when it is not unequivocal.

    An exact name wins; otherwise a single producer whose name contains the text. Fuzzy
    (trigram) matches are never chosen: a typo could point at another producer.
    """
    exact = [c for c in candidates if c.match == "exacta"]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    contains = [c for c in candidates if c.match == "contiene"]
    return contains[0] if len(contains) == 1 else None


async def get_position(ctx: ToolContext, args: GetPositionInput) -> GetPositionOutput:
    async with read_only_session(ctx.readonly_sessions) as session:
        candidates = await repo.find_productores(session, args.productor)
        chosen = resolve_candidates(candidates)
        rows = await repo.position(session, chosen.id, args.grano) if chosen else []
    if chosen is None:
        return GetPositionOutput(
            estado="ambiguo" if candidates else "no_encontrado",
            candidatos=[_candidato(c) for c in candidates],
            fuentes=[DEMO_SOURCE],
        )
    return GetPositionOutput(
        estado="encontrado",
        productor=_candidato(chosen),
        posiciones=[
            Posicion(
                grano=r.grano,
                tipo=r.tipo,
                operaciones=r.operaciones,
                toneladas_vendidas=r.toneladas_vendidas,
                toneladas_entregadas=r.toneladas_entregadas,
                toneladas_pendientes=r.toneladas_pendientes,
            )
            for r in rows
        ],
        fuentes=[f"{DEMO_SOURCE}, consulta del {ctx.today.isoformat()}"],
    )


GET_POSITION = AgentTool(
    name="get_position",
    description=(
        "Posición vendida de un productor de la cartera: por grano y tipo de operación, "
        "toneladas vendidas, entregadas y pendientes de entrega. Busca por nombre aproximado. "
        "Si el nombre coincide con varios productores devuelve estado 'ambiguo' y la lista de "
        "candidatos: preguntá cuál es, no elijas. Los datos de la cartera son ficticios."
    ),
    etiqueta="consultando la posición del productor...",
    input_model=GetPositionInput,
    output_model=GetPositionOutput,
    run=get_position,
)

# --- campaign_stats ------------------------------------------------------------------------

# Crop names as MAGyP publishes them (app/ingest/estimaciones.py CULTIVOS).
CULTIVOS_MAGYP = {
    "soja": "soja total",
    "soja 1ra": "soja 1ra",
    "soja 2da": "soja 2da",
    "maiz": "maíz",
    "trigo": "trigo total",
    "girasol": "girasol",
}
MAGYP_SOURCE = "MAGyP, Estimaciones agrícolas (datos abiertos)"


class CampaignStatsInput(ToolInput):
    cultivo: Literal["soja", "soja 1ra", "soja 2da", "maiz", "trigo", "girasol"] = Field(
        description="Cultivo."
    )
    campania: str | None = Field(
        default=None,
        pattern=r"^\d{4}/\d{4}$",
        description="Campaña AAAA/AAAA (ej. 2023/2024). Vacío: la última disponible.",
    )
    provincia: str | None = Field(
        default=None, max_length=60, description="Provincia. Vacío: total del país."
    )


class CampaignStatsOutput(ToolOutput):
    cultivo: str
    campania: str
    ambito: str
    departamentos: int
    superficie_sembrada_ha: Decimal | None
    superficie_cosechada_ha: Decimal | None
    produccion_t: Decimal | None
    rendimiento_kg_ha: Decimal | None


async def campaign_stats(ctx: ToolContext, args: CampaignStatsInput) -> CampaignStatsOutput:
    cultivo = CULTIVOS_MAGYP[args.cultivo]
    async with read_only_session(ctx.readonly_sessions) as session:
        campania = args.campania or await repo.latest_campaign(session, cultivo)
        if campania is None:
            raise ToolError(f"No hay estimaciones cargadas de {args.cultivo}.")
        provincia: str | None = None
        if args.provincia:
            provinces = await repo.matching_provinces(session, cultivo, args.provincia)
            if len(provinces) != 1:
                found = ", ".join(provinces) if provinces else "ninguna"
                raise ToolError(
                    f"La provincia '{args.provincia}' no es unívoca en los datos de "
                    f"{args.cultivo} (coincidencias: {found})."
                )
            provincia = provinces[0]
        totals = await repo.campaign_totals(session, cultivo, campania, provincia)
    if totals is None:
        raise ToolError(
            f"No hay estimaciones de {args.cultivo} para la campaña {campania}"
            + (f" en {provincia}" if provincia else "")
            + "."
        )
    return CampaignStatsOutput(
        cultivo=args.cultivo,
        campania=campania,
        ambito=provincia or "total país",
        departamentos=totals.departamentos,
        superficie_sembrada_ha=totals.superficie_sembrada_ha,
        superficie_cosechada_ha=totals.superficie_cosechada_ha,
        produccion_t=totals.produccion_tm,
        rendimiento_kg_ha=totals.rendimiento_kgxha,
        fuentes=[f"{MAGYP_SOURCE}, {cultivo}, campaña {campania}"],
    )


CAMPAIGN_STATS = AgentTool(
    name="campaign_stats",
    description=(
        "Estimaciones agrícolas oficiales (MAGyP) de una campaña: superficie sembrada y "
        "cosechada (ha), producción (t) y rendimiento (kg/ha), del país o de una provincia."
    ),
    etiqueta="consultando estimaciones de la campaña...",
    input_model=CampaignStatsInput,
    output_model=CampaignStatsOutput,
    run=campaign_stats,
)

# --- search_normas -------------------------------------------------------------------------

AGENT_SEARCH_K = 4


class SearchNormasInput(ToolInput):
    query: str = Field(min_length=3, max_length=300, description="Qué buscar en las normas.")
    grano: Grano | None = Field(default=None, description="Grano, si la pregunta es de uno.")


class PasajeNorma(BaseModel):
    cita: str
    seccion: str
    paginas: str
    texto: str
    score: float


class SearchNormasOutput(ToolOutput):
    encontrado: bool
    pasajes: list[PasajeNorma]
    mensaje: str | None = None


async def search_normas(ctx: ToolContext, args: SearchNormasInput) -> SearchNormasOutput:
    result = await run_search(
        ctx.readonly_sessions, ctx.embedder, args.query, grano=args.grano, k=AGENT_SEARCH_K
    )
    pasajes = [
        PasajeNorma(cita=p.cita, seccion=p.seccion, paginas=p.paginas, texto=p.texto, score=p.score)
        for p in result.pasajes
    ]
    return SearchNormasOutput(
        encontrado=result.encontrado,
        pasajes=pasajes,
        mensaje=None if result.encontrado else "No encontré pasajes relevantes en las normas.",
        fuentes=[f"{p.cita}, sección {p.seccion}, {p.paginas}" for p in pasajes],
    )


SEARCH_NORMAS = AgentTool(
    name="search_normas",
    description=(
        "Busca en las normas de calidad (soja, maíz, trigo) y en los reglamentos de futuros "
        "pasajes que respondan la consulta. Devuelve texto con documento, sección y página. "
        "No la uses para valores de merma por humedad: para eso está calc_merma."
    ),
    etiqueta="buscando en las normas...",
    input_model=SearchNormasInput,
    output_model=SearchNormasOutput,
    run=search_normas,
)
