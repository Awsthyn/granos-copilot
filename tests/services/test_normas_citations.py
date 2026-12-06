import pytest

from app.services.normas_citations import CitationFilter, verify_citations
from app.services.normas_search import Pasaje

PASAJES = [
    Pasaje(
        chunk_id=1,
        titulo="Norma XVII Soja (ficticia para el test)",
        cita="Norma XVII Soja",
        seccion="4",
        pagina_desde=3,
        pagina_hasta=4,
        texto="...",
        score=0.8,
    ),
    Pasaje(
        chunk_id=2,
        titulo="Reglamento de prueba",
        cita="Reglamento Operativo MTR",
        seccion="Art. 12",
        pagina_desde=7,
        pagina_hasta=7,
        texto="...",
        score=0.7,
    ),
]


def test_valid_citation_is_kept() -> None:
    """Protects real citations; rejects dropping one that matches a retrieved passage."""
    answer = "La muestra se toma al descargar [Norma XVII Soja, 4, p. 3]."

    result = verify_citations(answer, PASAJES)

    assert result.texto == answer
    assert [c.chunk_id for c in result.validas] == [1]
    assert result.descartadas == []


@pytest.mark.parametrize(
    "invented",
    [
        "[Norma XII Maíz, 4, p. 3]",  # document not retrieved
        "[Norma XVII Soja, 7, p. 3]",  # section not retrieved
        "[Norma XVII Soja, 4, p. 9]",  # page outside the passage
        "[Norma XVII Soja, 4, pp. 3-5]",  # range past the passage
    ],
)
def test_invented_citation_is_removed(invented: str) -> None:
    """Protects citation honesty; rejects showing a citation to a passage never retrieved."""
    answer = (
        f"La tolerancia es la del anexo {invented}. Se mide en recibo [Norma XVII Soja, 4, p. 4]."
    )

    result = verify_citations(answer, PASAJES)

    assert invented not in result.texto
    assert result.texto == (
        "La tolerancia es la del anexo. Se mide en recibo [Norma XVII Soja, 4, p. 4]."
    )
    assert [c.texto for c in result.descartadas] == [invented]
    assert [c.chunk_id for c in result.validas] == [1]


def test_citation_matching_ignores_case_accents_and_article_spelling() -> None:
    """Protects valid citations written loosely; rejects discarding 'artículo 12' for 'Art. 12'."""
    result = verify_citations(
        "Rige el horario [reglamento operativo mtr, Artículo 12, pág. 7].", PASAJES
    )

    assert [c.chunk_id for c in result.validas] == [2]


def test_citation_with_copied_field_labels_is_valid() -> None:
    """Protects a real Gemini output format; rejects discarding '[x, sección: 4, p. 3]'."""
    result = verify_citations("Se mide en recibo [Norma XVII Soja, sección: 4, p. 3].", PASAJES)

    assert [c.chunk_id for c in result.validas] == [1]


def test_stream_filter_removes_a_citation_split_across_fragments() -> None:
    """Protects the SSE stream; rejects leaking an invented citation token by token."""
    citation_filter = CitationFilter(PASAJES)
    fragments = [
        "Vale lo del anexo ",
        "[Norma XII",
        " Maíz, 2, p",
        ". 1] y lo de ",
        "[Norma XVII ",
        "Soja, 4, p. 3].",
    ]

    shown = "".join(citation_filter.feed(f) for f in fragments) + citation_filter.flush()

    assert "Maíz" not in shown
    assert shown.endswith("[Norma XVII Soja, 4, p. 3].")
    assert len(citation_filter.descartadas) == 1


def test_brackets_that_are_not_citations_pass_through() -> None:
    """Protects ordinary text; rejects deleting bracketed prose that isn't a citation."""
    answer = "Los rubros [humedad y materia extraña] se miden aparte [sin cerrar"

    result = verify_citations(answer, PASAJES)

    assert result.texto == answer
    assert result.descartadas == []
