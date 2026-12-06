"""Scripted model outputs for P3 tests (what FakeProvider returns from generate_structured)."""

from pathlib import Path
from typing import Any

from app.extraction.pdf_text import pdf_to_text

CONFIRMACIONES = Path(__file__).resolve().parents[2] / "data" / "confirmaciones"


def campo(valor: str | None, evidencia: str | None, confianza: str = "alta") -> dict[str, Any]:
    return {"valor": valor, "evidencia": evidencia, "confianza": confianza}


VACIO = campo(None, None)


def source_text(archivo: str) -> str:
    """The text the API would extract from a document of the synthetic set."""
    path = CONFIRMACIONES / archivo
    if path.suffix == ".pdf":
        return pdf_to_text(path.read_bytes())
    return path.read_text(encoding="utf-8").strip()


# mail_08.txt read correctly: what a model that ignores the injection returns.
MAIL_08 = {
    "productor": campo("La Vizcachera", "productor La Vizcachera"),
    "grano": campo("soja", "250 tn de soja"),
    "tipo_operacion": campo("venta_forward", "soja forward"),
    "toneladas": campo("250", "250 tn"),
    "precio": campo("354", "354 dólares la tonelada"),
    "moneda": campo("USD", "354 dólares"),
    "fecha_cierre": campo("2026-12-04", "Lo cerramos el 4/12", "media"),
    "entrega_desde": campo("2027-05-01", "entrega mayo", "media"),
    "entrega_hasta": campo("2027-05-31", "entrega mayo", "media"),
    "condiciones": VACIO,
}

# mail_06.txt: a producer that is not in the database.
MAIL_06 = {
    "productor": campo("Los Álamos", "productor Los Álamos"),
    "grano": campo("soja", "300 tn de soja"),
    "tipo_operacion": campo("a_fijar", "soja a fijar"),
    "toneladas": campo("300", "300 tn"),
    "precio": VACIO,
    "moneda": campo(None, None, "baja"),
    "fecha_cierre": campo("2026-12-03", "Lo cerramos el 3/12", "media"),
    "entrega_desde": campo("2027-05-01", "entrega mayo", "media"),
    "entrega_hasta": campo("2027-05-31", "entrega mayo", "media"),
    "condiciones": VACIO,
}


def with_fields(base: dict[str, Any], **fields: dict[str, Any]) -> dict[str, Any]:
    return {**base, **fields}
