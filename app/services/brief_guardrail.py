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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.services.brief_text import quantize
from app.services.market_snapshot import MarketSnapshot

MAX_CHARS = 900
MAX_DECIMALS_CHECKED = 4

_MONTH_NAMES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_POSITION_RE = re.compile(
    r"\b(?:ENE|FEB|MAR|ABR|MAY|JUN|JUL|AGO|SEP|OCT|NOV|DIC)\d{2}\b|\bDISPO\b", re.IGNORECASE
)
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?\b")
_WORD_DATE_RE = re.compile(
    rf"\b(\d{{1,2}})\s+de\s+({'|'.join(_MONTH_NAMES)})(?:\s+(?:de\s+)?(\d{{4}}))?\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_THOUSANDS_DOTS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_MIL_SUFFIX_RE = re.compile(r"\s*mil\b", re.IGNORECASE)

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


def parse_number(token: str) -> tuple[Decimal, int]:
    """'575.000' -> (575000, 0); '356,7' -> (356.7, 1); '356.7' -> (356.7, 1)."""
    if "," in token and "." in token:
        integer, _, fraction = token.replace(".", "").partition(",")
    elif "," in token:
        integer, _, fraction = token.partition(",")
    elif _THOUSANDS_DOTS_RE.match(token):
        integer, fraction = token.replace(".", ""), ""
    else:
        integer, _, fraction = token.partition(".")
    try:
        value = Decimal(f"{integer}.{fraction}" if fraction else integer)
    except InvalidOperation:
        raise ValueError(f"not a number: {token!r}") from None
    return value, len(fraction)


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


def _matches(value: Decimal, decimals: int, scale: int, allowed: Iterable[Decimal]) -> bool:
    if decimals > MAX_DECIMALS_CHECKED:
        return False
    return any(quantize(v / scale, decimals) == value for v in allowed)


def _date_ok(day: int, month: int, year: int | None, dates: set[date]) -> bool:
    return any(
        d.day == day and d.month == month and (year is None or d.year == year) for d in dates
    )


def _full_year(raw: str | None) -> int | None:
    if raw is None:
        return None
    return 2000 + int(raw) if len(raw) == 2 else int(raw)


def _strip_dates(text: str, dates: set[date], issues: list[str]) -> str:
    def check(match: re.Match[str], day: int, month: int, year: int | None) -> str:
        if not _date_ok(day, month, year, dates):
            issues.append(f"fecha que no está en el snapshot: {match.group(0)!r}")
        return " "

    text = _ISO_DATE_RE.sub(
        lambda m: check(m, int(m.group(3)), int(m.group(2)), int(m.group(1))), text
    )
    text = _WORD_DATE_RE.sub(
        lambda m: check(
            m, int(m.group(1)), _MONTH_NAMES.index(m.group(2).lower()) + 1, _full_year(m.group(3))
        ),
        text,
    )
    return _SLASH_DATE_RE.sub(
        lambda m: check(m, int(m.group(1)), int(m.group(2)), _full_year(m.group(3))), text
    )


def check_numbers(text: str, snapshot: MarketSnapshot) -> list[str]:
    """Issues for every date or number in `text` that is not in the snapshot."""
    issues: list[str] = []
    text = _strip_dates(text, allowed_dates(snapshot), issues)
    text = _POSITION_RE.sub(" ", text)
    allowed = allowed_values(snapshot)
    for match in _NUMBER_RE.finditer(text):
        value, decimals = parse_number(match.group(0))
        scale = 1000 if _MIL_SUFFIX_RE.match(text, match.end()) else 1
        if not _matches(value, decimals, scale, allowed):
            suffix = " mil" if scale == 1000 else ""
            issues.append(f"cifra que no está en el snapshot: {match.group(0)}{suffix}")
    return issues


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
