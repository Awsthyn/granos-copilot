from datetime import date
from decimal import Decimal

import pytest

from app.services.brief_guardrail import check_brief_text, check_numbers, parse_number
from app.services.brief_text import escape_markdown_v2, format_number
from app.services.market_snapshot import (
    NoMarketDataError,
    build_snapshot,
    business_days_between,
    position_month,
)
from tests.services.factories import (
    FRIDAY,
    MONDAY_AFTER,
    WEDNESDAY_AFTER,
    row,
    standard_rows,
    standard_snapshot,
)

# --- snapshot ------------------------------------------------------------------------------


def test_snapshot_keeps_two_nearest_active_positions_without_dispo_or_expired() -> None:
    """Protects 'the 2 nearest positions'; rejects DISPO, expired or farther months slipping in."""
    rows = [
        *standard_rows(),
        row("soja", "futuro", "356.5", posicion="DISPO"),
        row("soja", "futuro", "350.0", posicion="NOV26", fecha=date(2026, 11, 20)),  # expired
    ]

    soja = build_snapshot(rows, MONDAY_AFTER).granos[0]

    assert [f.posicion for f in soja.futuros] == ["DIC26", "ENE27"]
    assert soja.pizarra is not None
    assert soja.pizarra.precio == Decimal(575000)


def test_snapshot_lists_grains_in_fixed_order_and_skips_missing_ones() -> None:
    """Protects brief layout; rejects random grain order or empty entries for unloaded grains."""
    snapshot = standard_snapshot()

    assert [g.grano for g in snapshot.granos] == ["soja", "maiz", "trigo"]
    assert snapshot.snapshot_date == FRIDAY


def test_empty_snapshot_raises() -> None:
    """Protects 'no data, no brief'; rejects building a brief out of nothing."""
    with pytest.raises(NoMarketDataError):
        build_snapshot([], MONDAY_AFTER)


@pytest.mark.parametrize(
    ("as_of", "days", "stale"),
    [(FRIDAY, 0, False), (MONDAY_AFTER, 1, False), (WEDNESDAY_AFTER, 3, True)],
)
def test_staleness_counts_business_days(as_of: date, days: int, stale: bool) -> None:
    """Protects the stale-data notice; rejects calling Friday's close stale on Monday."""
    snapshot = standard_snapshot(as_of)

    assert snapshot.business_days_old == days
    assert snapshot.stale is stale


def test_business_day_and_position_helpers() -> None:
    """Protects date helpers; rejects counting weekends or misreading position labels."""
    assert business_days_between(date(2026, 12, 4), date(2026, 12, 7)) == 1
    assert business_days_between(date(2026, 12, 7), date(2026, 12, 4)) == 0
    assert position_month("ENE27") == date(2027, 1, 1)
    assert position_month("DISPO") is None


# --- formatting ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "decimals", "expected"),
    [("575000", 0, "575.000"), ("356.7", 1, "356,7"), ("1234567.891", 2, "1.234.567,89")],
)
def test_argentine_number_format(value: str, decimals: int, expected: str) -> None:
    """Protects how figures read for a producer; rejects English separators."""
    assert format_number(Decimal(value), decimals) == expected


def test_markdown_v2_escaping() -> None:
    """Protects Telegram delivery; rejects unescaped characters that make the API reject it."""
    assert escape_markdown_v2("US$ 358,0/t (+0,42%).") == r"US$ 358,0/t \(\+0,42%\)\."


# --- guardrail -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("575.000", (Decimal(575000), 0)),
        ("356,7", (Decimal("356.7"), 1)),
        ("356.7", (Decimal("356.7"), 1)),
    ],
)
def test_parse_number_understands_both_separators(
    token: str, expected: tuple[Decimal, int]
) -> None:
    """Protects number extraction; rejects reading '575.000' as 575."""
    assert parse_number(token) == expected


def test_guardrail_rejects_a_number_not_in_the_snapshot() -> None:
    """Protects 'every number comes from the source'; rejects an invented price."""
    issues = check_numbers("La soja cerró a $ 580.000/t en Rosario.", standard_snapshot())

    assert issues == ["cifra que no está en el snapshot: 580.000"]


def test_guardrail_accepts_copied_and_rounded_figures_dates_and_positions() -> None:
    """Protects the documented rounding tolerance; rejects false alarms on faithful text."""
    text = (
        "Soja $ 575.000/t (+0,88%) al 04/12/2026; ENE27 a US$ 359,0, DIC26 cerca de 358. "
        "Maíz 288 mil, subió 1,9% desde el 3 de diciembre."
    )

    assert check_numbers(text, standard_snapshot()) == []


def test_guardrail_rejects_wrong_rounding_and_unknown_dates() -> None:
    """Protects precision; rejects 1,8% for a 1.73% change and a date absent from the data."""
    snapshot = standard_snapshot()

    assert check_numbers("Soja +0,9% el 04/12.", snapshot) == []  # 0.88 rounds to 0.9
    assert check_numbers("Trigo +1,8% el 01/12.", snapshot) == [
        "fecha que no está en el snapshot: '01/12'",
        "cifra que no está en el snapshot: 1,8",
    ]


def test_guardrail_rejects_advice_and_overlong_text() -> None:
    """Protects the no-recommendation rule and the 900-char cap; rejects 'vendé' and long text."""
    result = check_brief_text(
        titulo="Soja firme",
        bullets=["Soja $ 575.000/t.", "Te conviene esperar.", "Vendé el maíz." + " ." * 450],
        cierre="Buen día.",
        cifras=[],
        snapshot=standard_snapshot(),
    )

    assert any("suena a recomendación: conviene, vendé" in issue for issue in result.issues)
    assert any("caracteres; el máximo es 900" in issue for issue in result.issues)
