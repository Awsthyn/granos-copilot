"""calc_merma: moisture shrink from the official tables in config/mermas_humedad.yaml only.

- Moisture at or below the receipt tolerance: no drying, so no shrink (the tables start one
  tenth above the tolerance).
- Above it: the drying shrink of the table row for that exact moisture plus the handling
  shrink printed under the table ("MERMA POR MANIPULEO: ADICIONAR ...").
- Moisture is measured to one decimal (Norma XVII 4.6, Norma XII 7.2.6): a value with more
  decimals, or past the last row, is an error. Nothing is interpolated or extrapolated.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.tools.base import AgentTool, ToolContext, ToolError, ToolInput, ToolOutput
from app.core.domain_config import GrainShrink

TONS = Decimal("0.001")  # kilogram precision


class CalcMermaInput(ToolInput):
    grano: Literal["soja", "maiz", "trigo"] = Field(description="Grano entregado.")
    humedad_pct: float = Field(
        gt=0, lt=100, description="Humedad medida, en %, con un decimal como máximo (ej. 15.3)."
    )
    toneladas_brutas: float = Field(gt=0, le=1_000_000, description="Toneladas brutas entregadas.")


class FilaTabla(BaseModel):
    humedad_pct: Decimal
    merma_secado_pct: Decimal


class CalcMermaOutput(ToolOutput):
    grano: str
    humedad_pct: Decimal
    toneladas_brutas: Decimal
    tolerancia_humedad_pct: Decimal
    dentro_de_tolerancia: bool
    fila_tabla: FilaTabla | None = Field(description="Fila de la tabla usada; null si no aplica.")
    merma_secado_pct: Decimal
    merma_manipuleo_pct: Decimal
    merma_total_pct: Decimal
    toneladas_merma: Decimal
    toneladas_netas: Decimal
    norma: str
    version: str


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _fuentes(table: GrainShrink) -> list[str]:
    pages = table.drying_shrink_table.pages
    paginas = f"p. {pages[0]}" if len(pages) == 1 else f"pp. {pages[0]}-{pages[-1]}"
    tolerance = table.receipt_tolerance
    return [
        f"{table.standard} ({table.version}): tabla de merma por humedad, {paginas}; "
        f"merma por manipuleo, p. {table.handling_shrink.page}",
        f"{table.standard}: tolerancia de recibo de humedad, sección {tolerance.section}, "
        f"p. {tolerance.page}",
    ]


def compute_merma(
    table: GrainShrink, grano: str, humedad: Decimal, brutas: Decimal
) -> CalcMermaOutput:
    if humedad != humedad.quantize(Decimal("0.1")):
        raise ToolError(
            f"La humedad se mide con un decimal y la tabla tiene una fila por décima; "
            f"recibí {humedad}. Pedí el valor medido con un decimal."
        )
    humedad = humedad.quantize(Decimal("0.1"))
    tolerancia = _decimal(table.receipt_tolerance.moisture_pct)
    rows = table.drying_shrink_table.rows
    fila: FilaTabla | None = None
    if humedad <= tolerancia:
        secado = manipuleo = Decimal(0)
    else:
        last = _decimal(rows[-1][0])
        if humedad > last:
            raise ToolError(
                f"La tabla de {grano} llega hasta {last} % de humedad; {humedad} % está fuera "
                "de la tabla y no extrapolo. La merma para esa humedad no está en la norma cargada."
            )
        match = next((r for r in rows if _decimal(r[0]) == humedad), None)
        if match is None:
            raise ToolError(f"La tabla de {grano} no tiene una fila para {humedad} % de humedad.")
        fila = FilaTabla(humedad_pct=_decimal(match[0]), merma_secado_pct=_decimal(match[1]))
        secado = fila.merma_secado_pct
        manipuleo = _decimal(table.handling_shrink.pct)
    total = secado + manipuleo
    netas = (brutas * (100 - total) / 100).quantize(TONS, rounding=ROUND_HALF_UP)
    return CalcMermaOutput(
        grano=grano,
        humedad_pct=humedad,
        toneladas_brutas=brutas,
        tolerancia_humedad_pct=tolerancia,
        dentro_de_tolerancia=fila is None,
        fila_tabla=fila,
        merma_secado_pct=secado,
        merma_manipuleo_pct=manipuleo,
        merma_total_pct=total,
        toneladas_merma=brutas - netas,
        toneladas_netas=netas,
        norma=table.standard,
        version=table.version,
        fuentes=_fuentes(table),
    )


async def calc_merma(ctx: ToolContext, args: CalcMermaInput) -> CalcMermaOutput:
    table = ctx.domain.mermas.grains.get(args.grano)
    if table is None:
        raise ToolError(f"No tengo la tabla de merma por humedad de {args.grano} en config/.")
    return compute_merma(
        table, args.grano, _decimal(args.humedad_pct), _decimal(args.toneladas_brutas)
    )


CALC_MERMA = AgentTool(
    name="calc_merma",
    description=(
        "Calcula la merma por humedad (secado + manipuleo) y las toneladas netas con la tabla "
        "oficial de la norma de calidad del grano. Devuelve la fila de la tabla usada y la "
        "fuente con página. Si la humedad está fuera de la tabla devuelve un error: no "
        "extrapola. Usala para cualquier pregunta de merma por humedad."
    ),
    etiqueta="calculando la merma...",
    input_model=CalcMermaInput,
    output_model=CalcMermaOutput,
    run=calc_merma,
)
