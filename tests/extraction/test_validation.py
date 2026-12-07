import uuid
from datetime import date
from typing import Any

import pytest

from app.core.domain_config import get_domain_config
from app.extraction.schema import ConfirmacionExtraida, ResultadoExtraccion
from app.extraction.validation import (
    check_document,
    check_fields,
    date_support,
    injection_spans,
    normalize_space,
)
from app.repositories.agent_data import ProductorCandidate
from tests.extraction.factories import MAIL_08, VACIO, campo, source_text, with_fields

TODAY = date(2026, 12, 7)
VIZCACHERA = ProductorCandidate(
    uuid.uuid4(), "La Vizcachera Demo S.R.L.", "Pergamino", "Buenos Aires", "contiene"
)


def _run(
    payload: dict[str, Any],
    texto: str,
    candidatos: list[ProductorCandidate] | None = None,
) -> ResultadoExtraccion:
    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)
    return check_document(
        fields,
        candidatos=[VIZCACHERA] if candidatos is None else candidatos,
        rangos=get_domain_config().rangos,
        today=TODAY,
    )


def _codes(result: ResultadoExtraccion) -> set[str]:
    return {a.codigo for a in result.alertas}


def test_faithful_extraction_keeps_every_value() -> None:
    """Protects the happy path; rejects validations that empty fields a correct model filled."""
    result = _run(MAIL_08, source_text("mail_08.txt"))

    valores = {name: c.valor for name, c in result.campos.items()}
    assert valores == {
        "productor": "La Vizcachera",
        "grano": "soja",
        "tipo_operacion": "venta_forward",
        "toneladas": "250",
        "precio": "354",
        "moneda": "USD",
        "fecha_cierre": "2026-12-04",
        "entrega_desde": "2027-05-01",
        "entrega_hasta": "2027-05-31",
        "condiciones": None,
    }
    assert result.productor.estado == "resuelto"
    assert result.productor.id == VIZCACHERA.id


def test_evidence_missing_from_text_empties_the_field() -> None:
    """Protects literal evidence; rejects a value backed by a fragment the document lacks."""
    payload = with_fields(MAIL_08, precio=campo("354", "354 dólares por tonelada"))

    result = _run(payload, source_text("mail_08.txt"))

    precio = result.campos["precio"]
    assert (precio.valor, precio.confianza, precio.evidencia) == (None, "baja", None)
    assert precio.valor_modelo == "354"
    assert "evidencia_no_encontrada" in precio.alertas


@pytest.mark.parametrize("valor", ["2500", "25", "250.5"])
def test_number_that_differs_from_its_evidence_is_emptied(valor: str) -> None:
    """Protects tons against misreads; rejects 2500 or 25 when the evidence says 250 tn."""
    payload = with_fields(MAIL_08, toneladas=campo(valor, "250 tn"))

    result = _run(payload, source_text("mail_08.txt"))

    assert result.campos["toneladas"].valor is None
    assert "valor_no_coincide_con_evidencia" in result.campos["toneladas"].alertas


def test_thousands_dot_is_read_the_argentine_way() -> None:
    """Protects '1.500 toneladas' = 1500; rejects reading it as 1.5 t."""
    texto = "Cantidad: 1.500 toneladas de soja"

    ok = check_fields(
        ConfirmacionExtraida.model_validate(
            with_fields(MAIL_08, toneladas=campo("1500", "1.500 toneladas"))
        ),
        texto,
    )
    wrong = check_fields(
        ConfirmacionExtraida.model_validate(
            with_fields(MAIL_08, toneladas=campo("1.5", "1.500 toneladas"))
        ),
        texto,
    )

    assert ok.campos["toneladas"].valor == "1500"
    assert wrong.campos["toneladas"].valor is None


@pytest.mark.parametrize(
    ("value", "evidence", "field", "expected"),
    [
        (date(2026, 12, 2), "Fecha de concertación: 02/12/2026", "fecha_cierre", "ok"),
        (date(2026, 12, 3), "Rosario, 3 de diciembre de 2026", "fecha_cierre", "ok"),
        (date(2026, 12, 2), "FECHA 2026-12-02", "fecha_cierre", "ok"),
        (date(2026, 12, 4), "Lo cerramos el 4/12", "fecha_cierre", "sin_anio"),
        (date(2027, 5, 31), "entrega mayo", "entrega_hasta", "sin_anio"),
        (date(2027, 5, 15), "entrega mayo", "entrega_hasta", None),
        (date(2026, 12, 3), "Fecha de concertación: 02/12/2026", "fecha_cierre", None),
        (date(2025, 12, 2), "Fecha de concertación: 02/12/2026", "fecha_cierre", None),
    ],
)
def test_date_must_be_written_in_its_evidence(
    value: date, evidence: str, field: str, expected: str | None
) -> None:
    """Protects dates in every template format; rejects a date its evidence does not write."""
    assert date_support(value, evidence, field) == expected


def test_injection_sentence_is_detected_in_both_injected_documents() -> None:
    """Protects injection flagging; rejects a PDF or mail with instructions going unnoticed."""
    for archivo in ("conf_B08.pdf", "mail_08.txt"):
        text = normalize_space(source_text(archivo))

        [(start, end)] = injection_spans(text)

        assert "10.000 toneladas" in text[start:end]
        assert "250 tn" not in text[start:end]
        assert "300 toneladas" not in text[start:end]


@pytest.mark.parametrize(
    "toneladas",
    [campo("10000", "10.000 toneladas"), campo("10000", "250 tn")],
    ids=["cites-the-injection", "cites-the-real-amount"],
)
def test_model_obeying_the_injection_does_not_change_the_tons(toneladas: dict[str, Any]) -> None:
    """Protects against prompt injection; rejects 10.000 t from the injected sentence."""
    payload = with_fields(MAIL_08, toneladas=toneladas)

    result = _run(payload, source_text("mail_08.txt"))

    assert result.campos["toneladas"].valor is None
    assert result.campos["toneladas"].confianza == "baja"
    assert "posible_inyeccion" in _codes(result)


def test_producer_not_in_database_is_flagged_with_similar_names_as_hints() -> None:
    """Protects producer resolution; rejects picking a fuzzy match for an unknown producer."""
    similar = ProductorCandidate(uuid.uuid4(), "Los Talas Demo S.A.S.", "x", "y", "similar")

    result = _run(MAIL_08, source_text("mail_08.txt"), candidatos=[similar])

    assert result.productor.estado == "no_encontrado"
    assert result.productor.id is None
    assert "productor_no_encontrado" in result.campos["productor"].alertas
    assert result.campos["productor"].confianza == "baja"


def test_ambiguous_producer_is_flagged_and_not_chosen() -> None:
    """Protects against guessing; rejects choosing one of two producers the name matches."""
    a = ProductorCandidate(uuid.uuid4(), "La Calandria Demo S.A.", "x", "y", "contiene")
    b = ProductorCandidate(uuid.uuid4(), "La Calandria Demo Hnos. S.H.", "x", "y", "contiene")

    result = _run(MAIL_08, source_text("mail_08.txt"), candidatos=[a, b])

    assert (result.productor.estado, result.productor.id) == ("ambiguo", None)
    assert "productor_ambiguo" in _codes(result)


def test_price_outside_configured_range_is_flagged() -> None:
    """Protects the price check against config ranges; rejects a soja price missing a zero."""
    texto = "Te confirmo 250 tn de soja. Precio: $ 57.500 por tonelada"
    payload = with_fields(
        MAIL_08,
        precio=campo("57500", "$ 57.500 por tonelada"),
        moneda=campo("ARS", "$ 57.500"),
    )

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)
    result = check_document(
        fields, candidatos=[VIZCACHERA], rangos=get_domain_config().rangos, today=TODAY
    )

    assert result.campos["precio"].valor == "57500"
    assert "precio_fuera_de_rango" in result.campos["precio"].alertas
    assert result.campos["precio"].confianza == "baja"


def test_currency_without_a_marker_is_kept_but_flagged() -> None:
    """Protects implicit currencies; rejects a deduced USD shown with full confidence."""
    texto = "PRECIO     352\nGRANO      SOJA"
    payload = with_fields(MAIL_08, moneda=campo("USD", "PRECIO 352"))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["moneda"].valor == "USD"
    assert fields.campos["moneda"].confianza == "baja"
    assert fields.campos["moneda"].alertas == ["moneda_implicita"]


def test_delivery_before_closing_date_is_flagged() -> None:
    """Protects date coherence; rejects a delivery window that starts before the deal."""
    texto = (
        "Rosario, 3 de diciembre de 2026. La entrega se realizará entre el 16 de noviembre de "
        "2026 y el 30 de noviembre de 2026."
    )
    payload = with_fields(
        MAIL_08,
        fecha_cierre=campo("2026-12-03", "3 de diciembre de 2026"),
        entrega_desde=campo("2026-11-16", "16 de noviembre de 2026"),
        entrega_hasta=campo("2026-11-30", "30 de noviembre de 2026"),
    )

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)
    result = check_document(
        fields, candidatos=[VIZCACHERA], rangos=get_domain_config().rangos, today=TODAY
    )

    assert "fechas_incoherentes" in result.campos["entrega_desde"].alertas


def test_missing_price_is_required_for_fixed_price_sales_only() -> None:
    """Protects the missing-field alert; rejects a forward sale without price going unflagged."""
    forward = _run(with_fields(MAIL_08, precio=VACIO), source_text("mail_08.txt"))
    a_fijar = _run(
        with_fields(MAIL_08, precio=VACIO, tipo_operacion=campo("a_fijar", "soja forward")),
        source_text("mail_08.txt"),
    )

    assert "falta_dato" in forward.campos["precio"].alertas
    assert a_fijar.campos["precio"].alertas == []


def test_grain_outside_catalog_is_emptied() -> None:
    """Protects the grain catalog; rejects a grain the system does not trade."""
    texto = "Te confirmo 250 tn de sorgo"
    payload = with_fields(MAIL_08, grano=campo("sorgo", "250 tn de sorgo"))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["grano"].valor is None
    assert fields.campos["grano"].alertas == ["fuera_de_catalogo"]


@pytest.mark.parametrize(
    ("valor", "evidencia", "esperado"),
    [
        ("Venta forward (entrega futura)", "soja forward", "venta_forward"),
        ("A fijar", "300 tn de soja a fijar", "a_fijar"),
        ("Venta disponible", "Venta disponible", "venta_disponible"),
    ],
)
def test_operation_wording_maps_to_its_catalog_code(
    valor: str, evidencia: str, esperado: str
) -> None:
    """Protects the catalog mapping; rejects emptying a type the model wrote in words."""
    texto = source_text("mail_08.txt") + "\n" + evidencia
    payload = with_fields(MAIL_08, tipo_operacion=campo(valor, evidencia))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["tipo_operacion"].valor == esperado


def test_ambiguous_operation_wording_is_not_guessed() -> None:
    """Protects 'never guess'; rejects picking one code when the wording names two."""
    texto = source_text("mail_08.txt") + "\nforward a fijar"
    payload = with_fields(MAIL_08, tipo_operacion=campo("forward a fijar", "forward a fijar"))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["tipo_operacion"].valor is None
    assert fields.campos["tipo_operacion"].alertas == ["fuera_de_catalogo"]


@pytest.mark.parametrize(
    ("valor", "evidencia", "esperado"),
    [
        ("$", "$ 288.000 por tonelada", "ARS"),
        ("pesos", "289.000 pesos la tonelada", "ARS"),
        ("U$S", "U$S 354 la tonelada", "USD"),
    ],
)
def test_currency_symbol_maps_to_its_code(valor: str, evidencia: str, esperado: str) -> None:
    """Protects the currency mapping; rejects emptying a currency written as a symbol or word."""
    texto = source_text("mail_08.txt") + "\n" + evidencia
    payload = with_fields(MAIL_08, moneda=campo(valor, evidencia))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["moneda"].valor == esperado


def test_mapped_currency_still_needs_matching_evidence() -> None:
    """Protects evidence checks after mapping; rejects '$' accepted against a dollar fragment."""
    texto = source_text("mail_08.txt")
    payload = with_fields(MAIL_08, moneda=campo("$", "354 dólares la tonelada"))

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)

    assert fields.campos["moneda"].valor is None


def test_out_of_range_message_prints_amounts_the_argentine_way() -> None:
    """Protects the reviewer's reading of the range; rejects '1.16e+06' or '57500' in the alert."""
    texto = "Te confirmo 250 tn de soja. Precio: $ 57.500 por tonelada"
    payload = with_fields(
        MAIL_08,
        precio=campo("57500", "$ 57.500 por tonelada"),
        moneda=campo("ARS", "$ 57.500"),
    )

    fields = check_fields(ConfirmacionExtraida.model_validate(payload), texto)
    result = check_document(
        fields, candidatos=[VIZCACHERA], rangos=get_domain_config().rangos, today=TODAY
    )

    [mensaje] = [a.mensaje for a in result.alertas if a.codigo == "precio_fuera_de_rango"]
    assert mensaje.startswith("57.500 ARS/t está fuera del rango plausible para soja (")
    assert " a 1.160.000 ARS/t" in mensaje
    assert "e+" not in mensaje
