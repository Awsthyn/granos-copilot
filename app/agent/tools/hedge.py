"""simulate_hedge: an illustrative short-futures hedge scenario. Not a recommendation.

Contract size comes from config/contratos_futuros.yaml. All prices in USD/t.

    contratos           = floor(toneladas / tamaño del contrato)
    toneladas cubiertas = contratos x tamaño;  remanente = toneladas - cubiertas
    resultado futuros   = (futuro entrada - futuro salida) x toneladas cubiertas  (venta)
    valor del físico    = disponible salida x toneladas
    resultado combinado = valor del físico + resultado futuros
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import Field

from app.agent.tools.base import AgentTool, ToolContext, ToolError, ToolInput, ToolOutput
from app.core.domain_config import FuturesContract

LEYENDA = "Escenario ilustrativo, no es una recomendación."
CENTS = Decimal("0.01")


class SimulateHedgeInput(ToolInput):
    grano: Literal["soja", "maiz", "trigo"] = Field(description="Grano a cubrir.")
    toneladas: float = Field(gt=0, le=1_000_000, description="Toneladas físicas a cubrir.")
    precio_futuro_entrada: float = Field(
        gt=0, description="Precio del futuro al vender la cobertura, en USD/t."
    )
    precio_futuro_salida: float = Field(
        gt=0, description="Precio del futuro al cerrar (recomprar) la cobertura, en USD/t."
    )
    precio_disponible_salida: float = Field(
        gt=0, description="Precio disponible (físico) al vender la mercadería, en USD/t."
    )
    base_esperada: float | None = Field(
        default=None,
        description="Base esperada (disponible - futuro), en USD/t. Opcional.",
    )


def _plain(value: float) -> str:
    """15.0 -> '15', -5.5 -> '-5,5': the user's own number, written back as they would."""
    text = format(Decimal(str(value)).normalize(), "f")
    return text.replace(".", ",")


def scenario_inputs(args: SimulateHedgeInput) -> str:
    """The prices the scenario actually used, appended by code so a misread input is visible."""
    parts = [
        f"{_plain(args.toneladas)} t de {args.grano}",
        f"futuro de entrada {_plain(args.precio_futuro_entrada)} USD/t",
        f"futuro de salida {_plain(args.precio_futuro_salida)} USD/t",
        f"disponible al salir {_plain(args.precio_disponible_salida)} USD/t",
    ]
    if args.base_esperada is not None:
        parts.append(f"base esperada {_plain(args.base_esperada)} USD/t")
    return "Valores usados en el escenario: " + ", ".join(parts) + "."


class SimulateHedgeOutput(ToolOutput):
    grano: str
    moneda: str
    tamanio_contrato_t: Decimal
    toneladas: Decimal
    contratos: int
    toneladas_cubiertas: Decimal
    toneladas_sin_cubrir: Decimal
    resultado_futuros_usd: Decimal
    valor_fisico_usd: Decimal
    resultado_combinado_usd: Decimal
    precio_efectivo_usd_t: Decimal
    base_realizada_usd_t: Decimal
    precio_esperado_con_base_usd_t: Decimal | None
    formula: list[str]
    leyenda: str


def _d(value: float) -> Decimal:
    return Decimal(str(value))


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}"


def compute_hedge(contract: FuturesContract, args: SimulateHedgeInput) -> SimulateHedgeOutput:
    if contract.quote_currency != "USD":
        raise ToolError(f"El contrato de {args.grano} no cotiza en USD; no puedo simularlo.")
    size = _d(contract.contract_size_t)
    toneladas = _d(args.toneladas)
    entrada = _d(args.precio_futuro_entrada)
    salida = _d(args.precio_futuro_salida)
    disponible = _d(args.precio_disponible_salida)

    contratos = int(toneladas // size)
    cubiertas = contratos * size
    remanente = toneladas - cubiertas
    futuros = ((entrada - salida) * cubiertas).quantize(CENTS, rounding=ROUND_HALF_UP)
    fisico = (disponible * toneladas).quantize(CENTS, rounding=ROUND_HALF_UP)
    combinado = fisico + futuros
    efectivo = (combinado / toneladas).quantize(CENTS, rounding=ROUND_HALF_UP)
    base_realizada = disponible - salida
    esperado = None if args.base_esperada is None else entrada + _d(args.base_esperada)

    formula = [
        f"contratos = piso({_fmt(toneladas)} t / {_fmt(size)} t) = {contratos}; "
        f"cubiertas = {_fmt(cubiertas)} t; sin cubrir = {_fmt(remanente)} t",
        f"resultado futuros = ({_fmt(entrada)} - {_fmt(salida)}) x {_fmt(cubiertas)} t "
        f"= {_fmt(futuros)} USD",
        f"valor del físico = {_fmt(disponible)} x {_fmt(toneladas)} t = {_fmt(fisico)} USD",
        f"resultado combinado = {_fmt(fisico)} + {_fmt(futuros)} = {_fmt(combinado)} USD "
        f"({_fmt(efectivo)} USD/t)",
        f"base realizada = {_fmt(disponible)} - {_fmt(salida)} = {_fmt(base_realizada)} USD/t",
    ]
    if esperado is not None:
        formula.append(
            f"precio esperado con base = {_fmt(entrada)} + ({_fmt(_d(args.base_esperada or 0))})"
            f" = {_fmt(esperado)} USD/t"
        )
    if contratos == 0:
        formula.append(
            f"{_fmt(toneladas)} t no llegan a un contrato de {_fmt(size)} t: no hay cobertura."
        )
    source = contract.source
    return SimulateHedgeOutput(
        grano=args.grano,
        moneda="USD",
        tamanio_contrato_t=size,
        toneladas=toneladas,
        contratos=contratos,
        toneladas_cubiertas=cubiertas,
        toneladas_sin_cubrir=remanente,
        resultado_futuros_usd=futuros,
        valor_fisico_usd=fisico,
        resultado_combinado_usd=combinado,
        precio_efectivo_usd_t=efectivo,
        base_realizada_usd_t=base_realizada,
        precio_esperado_con_base_usd_t=esperado,
        formula=formula,
        leyenda=LEYENDA,
        fuentes=[
            f"{source.document} ({source.version}): tamaño del contrato, sección "
            f"{contract.contract_size_section}, p. {source.page}",
            "Precios de entrada y salida: los informó el usuario (escenario, no datos de mercado)",
        ],
    )


async def simulate_hedge(ctx: ToolContext, args: SimulateHedgeInput) -> SimulateHedgeOutput:
    contract = ctx.domain.contratos.contracts.get(args.grano)
    if contract is None:
        raise ToolError(f"No tengo la especificación del contrato de futuros de {args.grano}.")
    return compute_hedge(contract, args)


SIMULATE_HEDGE = AgentTool(
    name="simulate_hedge",
    description=(
        "Simula un escenario ilustrativo de cobertura con venta de futuros: cantidad de "
        "contratos (y toneladas sin cubrir), resultado de los futuros, valor del físico y "
        "resultado combinado, con la fórmula. Los precios (USD/t) los tiene que dar el usuario "
        "o salir de get_prices. No es una recomendación: la salida trae una leyenda que tenés "
        "que incluir."
    ),
    etiqueta="armando el escenario de cobertura...",
    input_model=SimulateHedgeInput,
    output_model=SimulateHedgeOutput,
    run=simulate_hedge,
)
