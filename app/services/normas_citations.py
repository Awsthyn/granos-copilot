"""Citation check for RAG answers: every `[documento, sección, p. N]` must point at a passage
that was actually retrieved; anything else is removed before the user sees it.

`CitationFilter` works on the token stream: text outside brackets passes through at once,
a bracketed span is held until it closes and then emitted only if it is a valid citation.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.services.normas_search import Pasaje

_CITATION_RE = re.compile(
    r"^\[\s*(?P<cita>[^\[\],]+?)\s*,\s*(?P<seccion>[^\[\],]+?)\s*,\s*"
    r"(?:p|pp|pág|págs|pag|pags)\.?\s*(?P<desde>\d+)(?:\s*[-\u2013]\s*(?P<hasta>\d+))?\s*\]$",
    re.IGNORECASE,
)
# A bracket that stays open this long is prose, not a citation: release it unchecked.
MAX_CITATION_CHARS = 200


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(plain.replace("º", "").replace("°", "").split())


def _normalize_cita(value: str) -> str:
    # Models sometimes copy the field label from the passage header: "cita: Norma XVII Soja".
    return re.sub(r"^(cita|documento)\s*:\s*", "", _normalize(value))


def _normalize_seccion(value: str) -> str:
    seccion = _normalize(value)
    seccion = re.sub(r"^(seccion|secc?\.|punto|inciso)\s*:?\s*", "", seccion)
    seccion = re.sub(r"^articulo\s*", "art. ", seccion)
    seccion = re.sub(r"^art\.?\s*", "art. ", seccion)
    seccion = re.sub(r"^capitulo\s*", "cap. ", seccion)
    return re.sub(r"^cap\.?\s*", "cap. ", seccion)


@dataclass(frozen=True, slots=True)
class Cita:
    texto: str  # the citation as written in the answer
    chunk_id: int | None  # the passage it points at; None when discarded


def check_citation(span: str, pasajes: Sequence[Pasaje]) -> Cita | None:
    """A `[...]` span -> Cita if it is a citation (valid or not), None if it is not one."""
    match = _CITATION_RE.match(span)
    if match is None:
        return None
    cita = _normalize_cita(match["cita"])
    seccion = _normalize_seccion(match["seccion"])
    desde = int(match["desde"])
    hasta = int(match["hasta"] or desde)
    for pasaje in pasajes:
        if (
            _normalize_cita(pasaje.cita) == cita
            and _normalize_seccion(pasaje.seccion) == seccion
            and pasaje.pagina_desde <= desde <= hasta <= pasaje.pagina_hasta
        ):
            return Cita(span, pasaje.chunk_id)
    return Cita(span, None)


@dataclass
class CitationFilter:
    """Feed model fragments in order; get back text safe to show."""

    pasajes: Sequence[Pasaje]
    validas: list[Cita] = field(default_factory=list[Cita])
    descartadas: list[Cita] = field(default_factory=list[Cita])
    _emitted: list[str] = field(default_factory=list[str])
    _held: str = ""

    def feed(self, fragment: str) -> str:
        out: list[str] = []
        for char in fragment:
            if self._held:
                self._held += char
                if char == "]":
                    out.append(self._resolve(self._held))
                    self._held = ""
                elif char == "[" or len(self._held) > MAX_CITATION_CHARS:
                    # Not a citation after all: release all but a fresh opening bracket.
                    reopen = char == "["
                    out.append(self._held[:-1] if reopen else self._held)
                    self._held = "[" if reopen else ""
            elif char == "[":
                self._held = char
            else:
                out.append(char)
        text = "".join(out)
        self._emitted.append(text)
        return text

    def flush(self) -> str:
        """Release a bracket left open at the end (prose, never a citation)."""
        text, self._held = self._held, ""
        self._emitted.append(text)
        return text

    @property
    def text(self) -> str:
        """Everything emitted so far, with whitespace left by removed citations tidied."""
        return tidy("".join(self._emitted))

    def _resolve(self, span: str) -> str:
        cita = check_citation(span, self.pasajes)
        if cita is None:
            return span
        if cita.chunk_id is None:
            self.descartadas.append(cita)
            return ""
        self.validas.append(cita)
        return span


def tidy(text: str) -> str:
    text = re.sub(r"[ \t]+([.,;:)])", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


@dataclass(frozen=True, slots=True)
class VerifiedAnswer:
    texto: str
    validas: list[Cita]
    descartadas: list[Cita]


def verify_citations(answer: str, pasajes: Sequence[Pasaje]) -> VerifiedAnswer:
    """Whole-text version of the stream filter."""
    citation_filter = CitationFilter(pasajes)
    citation_filter.feed(answer)
    citation_filter.flush()
    return VerifiedAnswer(
        citation_filter.text, citation_filter.validas, citation_filter.descartadas
    )
