import itertools
from pathlib import Path

import pytest

from app.ingest.normas import (
    PREAMBLE,
    FuentesError,
    chunk_pages,
    embedding_text,
    heading,
    looks_like_table,
    parse_fuentes,
)

# Fictional regulation text shaped like the real PDFs (numbered sections across pages).
PAGES = [
    "NORMA DE PRUEBA\nAnexo ficticio\n1. OBJETO\nEsta norma fija las condiciones de calidad.",
    "Sigue el objeto en la segunda página.\n2. DEFINICIONES\n2.1. Grano dañado: el que...",
    "2.2. Materia extraña: todo lo que no es grano.\n3.- TOLERANCIAS\nSe aplican por rubro.",
]


def test_chunks_keep_section_and_page_range() -> None:
    """Protects page citations; rejects a chunk whose pages or section don't match its lines."""
    chunks = chunk_pages(PAGES)

    assert [(c.seccion, c.pagina_desde, c.pagina_hasta) for c in chunks] == [
        (PREAMBLE, 1, 1),
        ("1", 1, 2),
        ("2", 2, 3),
        ("3", 3, 3),
    ]
    assert chunks[2].texto.startswith("2. DEFINICIONES")
    assert "2.2. Materia extraña" in chunks[2].texto  # subsections stay in their section


def test_long_section_is_split_with_overlap_and_correct_pages() -> None:
    """Protects the size cap; rejects oversized chunks, lost text or pages from other windows."""
    pages = ["5. RUBROS\n" + "\n".join(f"Línea {i} de la página uno." for i in range(30))]
    pages.append("\n".join(f"Línea {i} de la página dos." for i in range(30)))

    chunks = chunk_pages(pages, max_chars=400, overlap_chars=60)

    assert len(chunks) > 2
    assert all(len(c.texto) <= 400 for c in chunks)
    assert {c.seccion for c in chunks} == {"5"}
    assert chunks[0].pagina_desde == chunks[0].pagina_hasta == 1
    assert chunks[-1].pagina_desde == chunks[-1].pagina_hasta == 2
    for previous, current in itertools.pairwise(chunks):
        assert current.texto.splitlines()[0] in previous.texto  # overlap carries context
    every_line = {line for c in chunks for line in c.texto.splitlines()}
    assert every_line == {line for page in pages for line in page.splitlines()}


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("3. TOLERANCIAS DE RECIBO", "3"),
        ("12.- MÉTODO DE ANÁLISIS", "12"),
        ("Artículo 15.- Liquidación", "Art. 15"),
        ("IV. DISPOSICIONES GENERALES", "Cap. IV"),
    ],
)
def test_heading_labels(text: str, label: str) -> None:
    """Protects citation labels; rejects a heading that is missed or labeled differently."""
    found = heading(text)
    assert found is not None
    assert found[0] == label


@pytest.mark.parametrize("text", ["3.6. Humedad", "1.5 % de merma", "Página 3 de 12", "2026"])
def test_non_headings_are_not_sections(text: str) -> None:
    """Protects section integrity; rejects subsections, numbers or footers opening sections."""
    assert heading(text) is None


def test_scrambled_table_text_is_flagged() -> None:
    """Protects ADR-010; rejects a one-number-per-line table passing as prose."""
    table = ["Humedad %", "Merma %", *[f"{14 + i / 10:.1f}" for i in range(12)]]
    prose = ["La humedad se determina sobre la muestra lacrada.", "Se aplica la tabla del anexo."]

    assert looks_like_table(table)
    assert not looks_like_table(prose)


def test_embedding_text_carries_document_and_section() -> None:
    """Protects retrieval context; rejects embedding a short chunk without its document."""
    assert embedding_text("Norma XVII Soja", "3", "Tolerancias.") == (
        "Norma XVII Soja — sección 3\nTolerancias."
    )


FUENTES = """# Fuentes
## a.pdf
- titulo: Norma ficticia A
- cita: Norma A
- organismo: Organismo de prueba
- url_fuente: https://example.org/a.pdf
- version: Res. 1/2020
- fecha_descarga: 2026-12-05
- granos: soja, maiz
"""


def test_fuentes_are_parsed_with_grains(tmp_path: Path) -> None:
    """Protects document metadata; rejects losing grains or the citation label."""
    path = tmp_path / "FUENTES.md"
    path.write_text(FUENTES, encoding="utf-8")

    fuente = parse_fuentes(path)["a.pdf"]

    assert (fuente.cita, fuente.granos) == ("Norma A", ("soja", "maiz"))


def test_fuentes_missing_field_is_an_error(tmp_path: Path) -> None:
    """Protects 'no value without a source'; rejects a document ingested without its URL."""
    path = tmp_path / "FUENTES.md"
    path.write_text(FUENTES.replace("- url_fuente: https://example.org/a.pdf\n", ""), "utf-8")

    with pytest.raises(FuentesError, match="url_fuente"):
        parse_fuentes(path)
