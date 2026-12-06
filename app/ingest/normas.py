"""Regulation PDFs -> section-aligned chunks with page numbers (no DB, no LLM here).

- Text is extracted per page with pypdf, so every line keeps its page number.
- Section headings: top-level numbered items ("3. ...", "3.- ..."), "Artículo N" and roman
  chapters ("IV. ..."). Subsections ("3.6.") stay inside their section.
- A section longer than MAX_CHARS is split at line boundaries with OVERLAP_CHARS of overlap.
- Chunks that look like tables are flagged `es_tabla` (see ADR-010).
"""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# ~800 tokens: Spanish prose averages roughly 4 characters per token.
MAX_CHARS = 3200
OVERLAP_CHARS = 300
PREAMBLE = "Encabezado"

_NUMBERED_RE = re.compile(r"^(\d{1,2})\s*\.-?\s+(\S.{0,150})$")
_ARTICLE_RE = re.compile(r"^Art[íi]culo\s+(\d{1,3})\s*[°º]?\s*[.:-]?\s*(.{0,150})$", re.IGNORECASE)
_ROMAN_RE = re.compile(r"^([IVXL]{1,6})\.\s+([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ ,.]{2,120})$")
_NUMBER_TOKEN_RE = re.compile(r"^[-+]?\d+(?:[.,]\d+)*%?$")

# A line is numeric when every token is a number (tables often extract one value per line),
# or when it has 3+ tokens and at least this share of them are numbers.
NUMERIC_LINE_SHARE = 0.6
# A chunk is a table when this share of its non-empty lines are numeric, or it has this many.
TABLE_LINE_SHARE = 0.4
TABLE_MIN_NUMERIC_LINES = 8


class FuentesError(ValueError):
    """FUENTES.md is missing a document or a required field."""


class FuenteDocumento(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    archivo: str = Field(min_length=1)
    titulo: str = Field(min_length=1, max_length=200)
    cita: str = Field(min_length=1, max_length=80)
    organismo: str = Field(min_length=1, max_length=120)
    url_fuente: str = Field(min_length=1, max_length=300)
    version: str = Field(min_length=1)
    fecha_descarga: date
    granos: tuple[str, ...] = ()


def parse_fuentes(path: Path) -> dict[str, FuenteDocumento]:
    """`## <archivo>` sections with `- clave: valor` lines -> metadata per file name."""
    entries: dict[str, dict[str, object]] = {}
    current: dict[str, object] | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            archivo = line[3:].strip()
            current = entries.setdefault(archivo, {"archivo": archivo})
        elif current is not None and line.startswith("- ") and ":" in line:
            key, _, value = line[2:].partition(":")
            key, value = key.strip(), value.strip()
            if key == "granos":
                current[key] = tuple(g.strip() for g in value.split(",") if g.strip())
            else:
                current[key] = value
    result: dict[str, FuenteDocumento] = {}
    for archivo, values in entries.items():
        try:
            result[archivo] = FuenteDocumento.model_validate(values)
        except ValidationError as exc:
            fields = ", ".join(".".join(map(str, e["loc"])) for e in exc.errors())
            raise FuentesError(f"{path.name}, {archivo}: missing or invalid {fields}") from None
    return result


def extract_pages(pdf_path: Path) -> list[str]:
    """Text of every page, in order (page N is index N-1)."""
    from pypdf import PdfReader  # imported here: only the ingestion command needs pypdf

    return [page.extract_text() or "" for page in PdfReader(pdf_path).pages]


@dataclass(frozen=True, slots=True)
class Line:
    page: int
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    label: str  # citation form: "3", "Art. 12", "Cap. IV", "Encabezado"
    title: str  # heading as written
    lines: tuple[Line, ...]


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    seccion: str
    pagina_desde: int
    pagina_hasta: int
    texto: str
    es_tabla: bool


def heading(text: str) -> tuple[str, str] | None:
    """(label, title) when `text` is a section heading, else None."""
    if match := _ARTICLE_RE.match(text):
        return f"Art. {match.group(1)}", text
    if match := _ROMAN_RE.match(text):
        return f"Cap. {match.group(1)}", text
    if match := _NUMBERED_RE.match(text):
        return match.group(1), text
    return None


def split_sections(pages: list[str]) -> list[Section]:
    sections: list[Section] = []
    label, title, lines = PREAMBLE, PREAMBLE, list[Line]()
    for page_number, page_text in enumerate(pages, start=1):
        for raw in page_text.splitlines():
            text = raw.strip()
            if not text:
                continue
            found = heading(text)
            if found is not None:
                if lines:
                    sections.append(Section(label, title, tuple(lines)))
                (label, title), lines = found, []
            lines.append(Line(page_number, text))
    if lines:
        sections.append(Section(label, title, tuple(lines)))
    return sections


def is_numeric_line(text: str) -> bool:
    tokens = text.split()
    if not tokens:
        return False
    numbers = sum(1 for token in tokens if _NUMBER_TOKEN_RE.match(token))
    if numbers == len(tokens):
        return True
    return len(tokens) >= 3 and numbers / len(tokens) >= NUMERIC_LINE_SHARE


def looks_like_table(lines: list[str]) -> bool:
    non_empty = [line for line in lines if line.strip()]
    if not non_empty:
        return False
    numeric = sum(1 for line in non_empty if is_numeric_line(line))
    return numeric >= TABLE_MIN_NUMERIC_LINES or numeric / len(non_empty) >= TABLE_LINE_SHARE


def _split_long_line(line: Line, max_chars: int) -> list[Line]:
    return [
        Line(line.page, line.text[start : start + max_chars])
        for start in range(0, len(line.text), max_chars)
    ]


def _windows(lines: list[Line], max_chars: int, overlap_chars: int) -> list[list[Line]]:
    """Consecutive groups of lines of at most `max_chars`, each starting with a short overlap."""
    pieces = [part for line in lines for part in _split_long_line(line, max_chars)]
    windows: list[list[Line]] = []
    current: list[Line] = []
    size = 0
    for line in pieces:
        if current and size + len(line.text) + 1 > max_chars:
            windows.append(current)
            overlap: list[Line] = []
            overlap_size = 0
            for previous in reversed(current):
                if overlap_size + len(previous.text) + 1 > overlap_chars:
                    break
                overlap.insert(0, previous)
                overlap_size += len(previous.text) + 1
            current, size = overlap, overlap_size
        current.append(line)
        size += len(line.text) + 1
    if current:
        windows.append(current)
    return windows


def chunk_pages(
    pages: list[str], max_chars: int = MAX_CHARS, overlap_chars: int = OVERLAP_CHARS
) -> list[ChunkDraft]:
    """Section-aligned chunks; every chunk carries the pages its lines came from."""
    drafts: list[ChunkDraft] = []
    for section in split_sections(pages):
        for window in _windows(list(section.lines), max_chars, overlap_chars):
            texts = [line.text for line in window]
            drafts.append(
                ChunkDraft(
                    seccion=section.label,
                    pagina_desde=min(line.page for line in window),
                    pagina_hasta=max(line.page for line in window),
                    texto="\n".join(texts),
                    es_tabla=looks_like_table(texts),
                )
            )
    return drafts


def embedding_text(titulo_documento: str, seccion: str, texto: str) -> str:
    """Text sent to the embedder. Built only from stored columns, so a resumed run embeds
    exactly what a fresh run would; the document title gives short chunks their context."""
    return f"{titulo_documento} — sección {seccion}\n{texto}"
