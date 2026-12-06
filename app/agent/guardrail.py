"""Checks on the agent's final answer, run before the user sees it.

1. Numbers: every number and date must appear in a tool result of the run, or in the user's
   own question (same matching rules as the P1 brief, app/services/number_check.py).
2. Advice: phrases that tell the user what to do or where the price is going are refused.
   A fixed list on purpose (auditable, testable); the prompt forbids advice too.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.number_check import Finding, find_unbacked

REMOVED = "[cifra quitada]"

# Phrases that recommend or forecast. Matched case-insensitively on word boundaries; accents
# optional where speakers drop them.
FORBIDDEN_PHRASES = (
    r"te recomiendo",
    r"le recomiendo",
    r"mi recomendaci[oó]n es",
    r"te (?:conviene|convendr[ií]a)",
    r"le (?:conviene|convendr[ií]a)",
    r"conviene (?:vender|esperar|comprar|cubrirse|cubrirte|fijar|retener)",
    r"deber[ií]as (?:vender|esperar|comprar|cubrirte|fijar|retener)",
    r"yo (?:vender[ií]a|esperar[ií]a|comprar[ií]a|me cubrir[ií]a|fijar[ií]a)",
    r"(?:vend[eé]|esper[aá]|cubrite|fij[aá]) (?:hoy|ya|ahora)",
    r"es (?:un )?buen momento para",
    r"el precio va a (?:subir|bajar)",
    r"(?:va|van) a (?:subir|bajar) (?:los precios|el precio)",
    r"seguro (?:sube|baja)",
)
_FORBIDDEN_RE = re.compile(r"\b(?:" + "|".join(FORBIDDEN_PHRASES) + r")\b", re.IGNORECASE)

# Shown instead of an answer that keeps giving advice after the retry. No numbers in it.
SAFE_ADVICE_ANSWER = (
    "No puedo recomendarte si vender, esperar o cubrirte, ni anticipar hacia dónde va el "
    "precio. Sí puedo mostrarte los precios guardados, la posición del productor o armar un "
    "escenario ilustrativo de cobertura con los precios que me indiques."
)


@dataclass(frozen=True, slots=True)
class AnswerCheck:
    unbacked: list[Finding]
    advice: list[str]

    @property
    def ok(self) -> bool:
        return not self.unbacked and not self.advice

    def issues(self) -> list[str]:
        out = [f"la cifra {f.text!r} no está en ningún resultado" for f in self.unbacked]
        out += [f"suena a recomendación: {a!r}" for a in self.advice]
        return out


def check_answer(text: str, values: set[Decimal], dates: set[date]) -> AnswerCheck:
    advice = sorted({m.group(0).lower() for m in _FORBIDDEN_RE.finditer(text)})
    return AnswerCheck(unbacked=find_unbacked(text, values, dates), advice=advice)


def remove_unbacked(text: str, findings: list[Finding]) -> str:
    """Replace each unbacked number or date with a visible marker."""
    for finding in sorted(findings, key=lambda f: f.start, reverse=True):
        text = text[: finding.start] + REMOVED + text[finding.end :]
    return text


def removal_note(count: int) -> str:
    cifras = "una cifra" if count == 1 else "algunas cifras"
    return (
        f"Nota: quité {cifras} que no pude verificar con los datos consultados "
        f"(marcadas como {REMOVED})."
    )
