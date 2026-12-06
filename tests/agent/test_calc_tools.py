"""calc_merma and simulate_hedge: pure code over config/, no database and no LLM."""

from datetime import date
from decimal import Decimal

import pytest

from app.agent.tools.base import ToolContext, ToolError
from app.agent.tools.hedge import LEYENDA, SimulateHedgeInput, compute_hedge
from app.agent.tools.merma import CALC_MERMA, CalcMermaOutput, compute_merma
from app.core.domain_config import get_domain_config

DOMAIN = get_domain_config()


def _merma(grano: str, humedad: str, brutas: str) -> CalcMermaOutput:
    table = next(t for name, t in DOMAIN.mermas.grains.items() if name == grano)
    return compute_merma(table, grano, Decimal(humedad), Decimal(brutas))


# Each case: a row of config/mermas_humedad.yaml (moisture, drying shrink) and the handling
# shrink printed under that grain's table, copied from the YAML. Net tons written by hand.
@pytest.mark.parametrize(
    ("grano", "humedad", "brutas", "secado", "manipuleo", "netas"),
    [
        ("soja", "15.0", "100", "2.30", "0.25", "97.450"),  # row [15.0, 2.30]
        ("maiz", "14.6", "200", "1.27", "0.25", "196.960"),  # row [14.6, 1.27]
        ("trigo", "14.1", "50", "0.69", "0.10", "49.605"),  # row [14.1, 0.69]
    ],
)
def test_calc_merma_uses_the_table_row(
    grano: str, humedad: str, brutas: str, secado: str, manipuleo: str, netas: str
) -> None:
    """Protects the official shrink; rejects a value that isn't the table row plus handling."""
    result = _merma(grano, humedad, brutas)

    assert result.fila_tabla is not None
    assert result.fila_tabla.humedad_pct == Decimal(humedad)
    assert result.merma_secado_pct == Decimal(secado)
    assert result.merma_manipuleo_pct == Decimal(manipuleo)
    assert result.merma_total_pct == Decimal(secado) + Decimal(manipuleo)
    assert result.toneladas_netas == Decimal(netas)
    assert result.toneladas_merma == Decimal(brutas) - Decimal(netas)
    assert any("p. " in fuente for fuente in result.fuentes)


def test_calc_merma_within_tolerance_has_no_shrink() -> None:
    """Protects receipt tolerance; rejects charging drying or handling at 13.5% soy moisture."""
    result = _merma("soja", "13.5", "100")

    assert result.dentro_de_tolerancia
    assert result.fila_tabla is None
    assert result.merma_total_pct == 0
    assert result.toneladas_netas == Decimal("100.000")


@pytest.mark.parametrize("humedad", ["25.1", "30.0"])
def test_calc_merma_beyond_the_table_does_not_extrapolate(humedad: str) -> None:
    """Protects 'no invented values'; rejects a shrink extrapolated past the last table row."""
    with pytest.raises(ToolError, match="no extrapolo"):
        _merma("soja", humedad, "100")


def test_calc_merma_rejects_more_precision_than_the_table() -> None:
    """Protects exact lookup; rejects interpolating 15.05% between two table rows."""
    with pytest.raises(ToolError, match="un decimal"):
        _merma("soja", "15.05", "100")


def test_simulate_hedge_hand_computed_case() -> None:
    """Protects the hedge arithmetic; rejects any deviation from a case worked out by hand.

    350 t of soy, contract 100 t: 3 contracts, 300 t covered, 50 t uncovered.
    Futures: (359 - 340) x 300 = 5,700. Physical: 335 x 350 = 117,250.
    Combined: 122,950 = 351.29 USD/t. Realized basis 335 - 340 = -5; expected 359 - 10 = 349.
    """
    args = SimulateHedgeInput(
        grano="soja",
        toneladas=350,
        precio_futuro_entrada=359,
        precio_futuro_salida=340,
        precio_disponible_salida=335,
        base_esperada=-10,
    )

    result = compute_hedge(DOMAIN.contratos.contracts["soja"], args)

    assert (result.contratos, result.toneladas_cubiertas, result.toneladas_sin_cubrir) == (
        3,
        Decimal(300),
        Decimal(50),
    )
    assert result.resultado_futuros_usd == Decimal("5700.00")
    assert result.valor_fisico_usd == Decimal("117250.00")
    assert result.resultado_combinado_usd == Decimal("122950.00")
    assert result.precio_efectivo_usd_t == Decimal("351.29")
    assert result.base_realizada_usd_t == Decimal(-5)
    assert result.precio_esperado_con_base_usd_t == Decimal(349)
    assert result.leyenda == LEYENDA == "Escenario ilustrativo, no es una recomendación."
    assert any("sección 3" in fuente for fuente in result.fuentes)


def test_simulate_hedge_below_one_contract_covers_nothing() -> None:
    """Protects partial lots; rejects a fractional contract for 60 t on a 100 t contract."""
    args = SimulateHedgeInput(
        grano="maiz",
        toneladas=60,
        precio_futuro_entrada=180,
        precio_futuro_salida=170,
        precio_disponible_salida=175,
    )

    result = compute_hedge(DOMAIN.contratos.contracts["maiz"], args)

    assert (result.contratos, result.resultado_futuros_usd) == (0, Decimal("0.00"))
    assert result.toneladas_sin_cubrir == Decimal(60)


async def test_calc_merma_without_a_lot_returns_the_standard_values() -> None:
    """Protects norm lookups via calc_merma; rejects a model forced to invent a moisture."""
    ctx = ToolContext(
        readonly_sessions=None,  # pyright: ignore[reportArgumentType]
        embedder=None,  # pyright: ignore[reportArgumentType]
        domain=DOMAIN,
        today=date(2026, 12, 6),
    )
    result = await CALC_MERMA.execute(ctx, {"grano": "trigo"})

    trigo = DOMAIN.mermas.grains["trigo"]
    assert result.tolerancia_humedad_pct == Decimal(str(trigo.receipt_tolerance.moisture_pct))
    assert result.manipuleo_norma_pct == Decimal(str(trigo.handling_shrink.pct))
    assert result.merma_total_pct is None
    assert result.toneladas_netas is None
    assert any("manipuleo" in f for f in result.fuentes)


def test_calc_merma_without_tons_gives_percentages_only() -> None:
    """Protects partial questions; rejects net tons invented when no gross tons were given."""
    table = DOMAIN.mermas.grains["soja"]
    result = compute_merma(table, "soja", Decimal("15.0"), None)

    assert result.merma_total_pct == Decimal("2.55")
    assert result.toneladas_netas is None
    assert result.toneladas_merma is None
