"""Deterministic checks on LLM-written brief text, run before anything is sent.

1. Every number in the text must come from the snapshot. Tolerance: a written number
   matches a snapshot value if that value, rounded half-up to the decimals the text uses,
   equals it (356,7 matches 356.70; 357 matches 356.7; "575 mil" matches 575000).
   Signs are ignored ("bajó 0,93%" and "-0,93%" both match a change of -0.93).
   Dates must be dates present in the snapshot; futures position labels (MAY27, DISPO)
   are not numbers.
2. No buy/sell/hedge advice (keyword heuristic; the prompt forbids it too).
3. At most MAX_CHARS characters of brief text.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.market_snapshot import MarketSnapshot
from app.services.number_check import find_unbacked
from app.services.number_check import parse_number as parse_number  # re-exported (C3 API)

MAX_CHARS = 900

# Advice phrasing in Rioplatense Spanish. A heuristic, not a classifier: false positives cost
# a retry or the template fallback, which is the safe direction.
_ADVICE_RE = re.compile(
    r"\b(vend[eé]|vendan|compr[aá]|compren|cubr[ií]te|cubrirse|conviene|recomend\w*|recomiend\w*|"
    r"suger\w*|sugier\w*|aconsej\w*|deber[ií]as|buen momento para|hay que (?:vender|comprar))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class GuardrailResult:
    issues: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.issues


def allowed_values(snapshot: MarketSnapshot) -> set[Decimal]:
    values: set[Decimal] = set()
    for point in snapshot.points():
        for value in (
            point.precio,
            point.precio_anterior,
            point.variacion_abs,
            point.variacion_pct,
        ):
            if value is not None:
                values.add(abs(value))
    return values


def allowed_dates(snapshot: MarketSnapshot) -> set[date]:
    dates = {snapshot.as_of, snapshot.snapshot_date}
    for point in snapshot.points():
        dates.add(point.fecha)
        if point.fecha_anterior:
            dates.add(point.fecha_anterior)
    return dates


def check_numbers(text: str, snapshot: MarketSnapshot) -> list[str]:
    """Issues for every date or number in `text` that is not in the snapshot."""
    return [
        f"fecha que no está en el snapshot: {f.text!r}"
        if f.kind == "fecha"
        else f"cifra que no está en el snapshot: {f.text}"
        for f in find_unbacked(text, allowed_values(snapshot), allowed_dates(snapshot))
    ]


def check_brief_text(
    *, titulo: str, bullets: list[str], cierre: str, cifras: list[str], snapshot: MarketSnapshot
) -> GuardrailResult:
    body = "\n".join([titulo, *bullets, cierre])
    issues = check_numbers("\n".join([body, *cifras]), snapshot)
    advice = sorted({m.group(0).lower() for m in _ADVICE_RE.finditer(body)})
    if advice:
        issues.append(f"suena a recomendación: {', '.join(advice)}")
    if len(body) > MAX_CHARS:
        issues.append(f"texto de {len(body)} caracteres; el máximo es {MAX_CHARS}")
    return GuardrailResult(tuple(issues))
