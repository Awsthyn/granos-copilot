import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.ingest.a3 import A3Error, futures_symbols, parse_settlement, parse_symbol
from app.ingest.commands import format_checks
from app.ingest.estimaciones import iter_estimaciones
from app.ingest.precios import (
    GRANOSAR_FUENTE,
    PrecioRow,
    PriceFileError,
    drop_excluded,
    load_exclusions,
    merge_rows,
    parse_granosar_historico,
    parse_granosar_pizarra_usd,
    read_precios_csv,
    write_precios_csv,
)
from app.repositories.data_quality import CheckResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _json(*parts: str) -> Any:
    return json.loads(FIXTURES.joinpath(*parts).read_text(encoding="utf-8"))


# --- granos.ar -----------------------------------------------------------------------------


def test_granosar_history_becomes_ars_pizarra_rows() -> None:
    """Protects the pizarra parser; rejects rows without ARS, Rosario, source or real flag."""
    rows = parse_granosar_historico(_json("granosar", "historico_10.json"))

    assert len(rows) == 40  # 10 sessions x 4 grains (sorgo is not loaded)
    soja = next(r for r in rows if r.grano == "soja" and r.fecha == date(2026, 12, 3))
    assert soja.precio == Decimal(575000)
    assert (soja.tipo, soja.plaza, soja.posicion, soja.moneda) == (
        "pizarra",
        "Rosario",
        None,
        "ARS",
    )
    assert soja.fuente == GRANOSAR_FUENTE
    assert soja.es_ilustrativo is False


def test_granosar_null_means_no_quote_and_values_are_kept_verbatim() -> None:
    """Protects source fidelity; rejects inventing a price for a null or 'fixing' an odd one."""
    payload = {
        "data": {
            "unidad": "ARS/tn",
            "serie": [
                {"fecha": "2025-11-18", "soja": None, "maiz": 257.3, "trigo": 1, "girasol": 2}
            ],
        }
    }

    rows = parse_granosar_historico(payload)

    assert [r.grano for r in rows] == ["maiz", "trigo", "girasol"]
    assert rows[0].precio == Decimal("257.3")


def test_granosar_unexpected_unit_is_rejected() -> None:
    """Protects currency correctness; rejects loading a series published in another unit."""
    with pytest.raises(ValueError, match=r"unexpected granos\.ar unit"):
        parse_granosar_historico({"data": {"unidad": "USD/tn", "serie": []}})


def test_granosar_latest_usd_prices() -> None:
    """Protects the DISPO sanity print; rejects mixing session dates or keeping sorgo."""
    fecha, prices = parse_granosar_pizarra_usd(_json("granosar", "pizarra.json"))

    assert fecha == date(2026, 12, 3)
    assert prices["soja"] == Decimal("356.7")
    assert "sorgo" not in prices


# --- price CSV -----------------------------------------------------------------------------


def _row(**overrides: object) -> PrecioRow:
    values: dict[str, object] = {
        "fecha": "2026-12-03",
        "grano": "soja",
        "tipo": "pizarra",
        "plaza": "Rosario",
        "precio": "575000",
        "moneda": "ARS",
        "fuente": "test (ficticio)",
        "es_ilustrativo": True,
    }
    values.update(overrides)
    return PrecioRow.model_validate(values)


def test_price_csv_round_trip(tmp_path: Path) -> None:
    """Protects the versioned price file; rejects losing posicion, flags or decimals on write."""
    rows = [_row(), _row(tipo="futuro", posicion="MAY27", precio="344.5", moneda="USD")]
    path = tmp_path / "precios.csv"

    write_precios_csv(path, rows)

    assert read_precios_csv(path) == rows
    assert path.read_bytes().count(b"\r\n") == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"precio": "0"},
        {"precio": "-1"},
        {"posicion": "MAY27"},
        {"tipo": "futuro"},
        {"grano": "sorgo"},
        {"moneda": "EUR"},
    ],
)
def test_invalid_price_rows_are_rejected(overrides: dict[str, object]) -> None:
    """Protects ingestion; rejects non-positive prices, wrong positions, grains or currencies."""
    with pytest.raises(ValueError, match="validation error"):
        _row(**overrides)


def test_invalid_csv_row_reports_its_line(tmp_path: Path) -> None:
    """Protects fixing bad files; rejects an error that does not say which line failed."""
    path = tmp_path / "precios.csv"
    write_precios_csv(path, [_row()])
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("2026-12-04,soja,pizarra,Rosario,,abc,ARS,test,true\n")

    with pytest.raises(PriceFileError, match=r"precios\.csv:3: invalid precio"):
        read_precios_csv(path)


def test_merge_prefers_new_rows_for_the_same_key() -> None:
    """Protects re-downloads; rejects keeping a stale price when the source republishes it."""
    merged = merge_rows([_row(precio="1")], [_row(precio="2"), _row(fecha="2026-12-04")])

    assert [(r.fecha, r.precio) for r in merged] == [
        (date(2026, 12, 3), Decimal(2)),
        (date(2026, 12, 4), Decimal(575000)),
    ]


# --- A3 / reMarkets ------------------------------------------------------------------------


def test_only_rosario_futures_symbols_are_selected() -> None:
    """Protects futures capture; rejects options, spreads and other markets' instruments."""
    payload = _json("a3", "instruments_all.json")
    payload["instruments"].append({"instrumentId": {"symbol": "SOJ.ROS/MAY27-JUL27"}})

    assert futures_symbols(payload) == [
        "MAI.ROS/DIC26",
        "SOJ.ROS/DISPO",
        "SOJ.ROS/MAY27",
        "TRI.ROS/ENE27",
    ]
    assert parse_symbol("MAI.ROS/ABR27 168 P") is None


def test_settlement_is_parsed_with_session_date() -> None:
    """Protects settlement prices; rejects a wrong date, grain or position from the SE entry."""
    ajuste = parse_settlement("SOJ.ROS/DISPO", _json("a3", "marketdata_se_soj_dispo.json"))

    assert ajuste is not None
    assert (ajuste.grano, ajuste.posicion, ajuste.fecha) == ("soja", "DISPO", date(2026, 12, 4))
    assert ajuste.precio == Decimal("356.5")


def test_missing_settlement_is_skipped_not_invented() -> None:
    """Protects 'no data, no number'; rejects producing a price when SE is null."""
    assert parse_settlement("SOJ.ROS/ABR27", _json("a3", "marketdata_se_missing.json")) is None


def test_marketdata_error_status_raises() -> None:
    """Protects against silent API failures; rejects treating an ERROR answer as 'no price'."""
    with pytest.raises(A3Error, match="ERROR"):
        parse_settlement("SOJ.ROS/DISPO", {"status": "ERROR"})


# --- MAGyP estimates -----------------------------------------------------------------------


def test_estimaciones_keep_traded_crops_and_blank_values() -> None:
    """Protects the MAGyP load; rejects other crops or turning blank cells into zeros."""
    rows = list(iter_estimaciones(FIXTURES / "estimaciones_sample.csv"))

    assert len(rows) == 6
    assert "ajo" not in {r.cultivo for r in rows}
    blank = next(r for r in rows if r.cultivo == "soja 2da")
    assert blank.superficie_sembrada_ha == Decimal(500)
    assert (blank.produccion_tm, blank.rendimiento_kgxha) == (None, None)


# --- check output --------------------------------------------------------------------------


def test_check_table_lists_each_check_with_count_and_example() -> None:
    """Protects the check report; rejects a table that hides a failing check or its example."""
    table = format_checks(
        [
            CheckResult("precio_no_positivo", "Precios <= 0", 0, None),
            CheckResult("hueco_en_serie", "Huecos", 2, "soja pizarra Rosario: sin datos"),
        ]
    )

    rows = [line.split(None, 3) for line in table.splitlines()[2:4]]
    assert rows == [
        ["precio_no_positivo", "OK", "0", "-"],
        ["hueco_en_serie", "FALLA", "2", "soja pizarra Rosario: sin datos"],
    ]
    assert "1 chequeo(s) con problemas" in table


# --- reviewed exclusions -------------------------------------------------------------------


def test_exclusions_file_is_valid_and_keeps_the_published_value() -> None:
    """Protects the exclusion audit trail; rejects an entry without published value or reason."""
    exclusions = load_exclusions()

    maiz = next(
        e for e in exclusions if e.key == (date(2025, 11, 18), "maiz", "pizarra", "Rosario", None)
    )
    assert maiz.valor_publicado == Decimal("257.3")
    assert maiz.motivo


def test_excluded_price_is_dropped_even_if_the_source_republishes_it() -> None:
    """Protects the cleaned series; rejects a re-download bringing back the excluded price."""
    payload = {
        "data": {
            "unidad": "ARS/tn",
            "serie": [{"fecha": "2025-11-18", "soja": 330000, "maiz": 257.3}],
        }
    }

    rows, skipped = drop_excluded(parse_granosar_historico(payload), load_exclusions())

    assert [(r.grano, r.precio) for r in rows] == [("soja", Decimal(330000))]
    assert skipped == 1
