import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.extraction.validation import evidence_numbers, normalize_space
from app.ingest.demo import DEFAULT_SEED
from app.ingest.demo import generate as demo_generate
from app.scripts.make_confirmations import generate
from tests.extraction.factories import CONFIRMACIONES, source_text


def _labels() -> list[dict[str, Any]]:
    payload = json.loads((CONFIRMACIONES / "labels.json").read_text(encoding="utf-8"))
    return payload["documentos"]


def test_labels_cover_every_document_and_the_requested_mix() -> None:
    """Protects the eval set's shape; rejects a missing file or a template left out."""
    labels = _labels()
    files = {p.name for p in CONFIRMACIONES.iterdir() if p.suffix in (".pdf", ".txt")}

    assert {label["archivo"] for label in labels} == files
    assert Counter(label["origen"] for label in labels) == {"pdf": 25, "mail": 8}
    assert {label["plantilla"] for label in labels if label["origen"] == "pdf"} == {"A", "B", "C"}


def test_hard_cases_are_present() -> None:
    """Protects the hard cases the eval needs; rejects a set without injection or bad data."""
    tags = Counter(tag for label in _labels() for tag in label["casos"])

    assert tags["prompt_injection"] == 2
    for tag in (
        "fecha_dd/mm/aaaa",
        "fecha_larga",
        "fecha_iso",
        "miles",
        "moneda_implicita",
        "campo_faltante",
        "productor_inexistente",
        "precio_fuera_de_rango",
    ):
        assert tags[tag] >= 1, tag


def test_label_values_are_written_in_each_document() -> None:
    """Protects label/document agreement; rejects a label whose tons or price the text lacks."""
    for label in _labels():
        text = normalize_space(source_text(label["archivo"]))
        numbers = evidence_numbers(text)
        esperado = label["esperado"]

        assert esperado["productor_texto"] in text, label["archivo"]
        assert Decimal(esperado["toneladas"]) in numbers, label["archivo"]
        if esperado["precio"] is not None:
            assert Decimal(esperado["precio"]) in numbers, label["archivo"]


def test_expected_producers_exist_in_the_demo_portfolio() -> None:
    """Protects producer labels; rejects a label naming a producer the demo base lacks."""
    names = {p.razon_social for p in demo_generate(DEFAULT_SEED).productores}

    expected = {label["esperado"]["productor"] for label in _labels()}

    assert None in expected  # the unknown and the ambiguous producer
    assert expected - {None} <= names
    assert "Los Álamos" not in {n.split(" Demo")[0] for n in names}


def test_generator_reproduces_the_committed_set(tmp_path: Path) -> None:
    """Protects reproducibility; rejects committed documents that the script no longer makes."""
    generate(tmp_path)

    for path in CONFIRMACIONES.iterdir():
        assert (tmp_path / path.name).read_bytes() == path.read_bytes(), path.name
