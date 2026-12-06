"""Find numbers and dates in LLM-written text that no trusted value backs.

Shared by the P1 brief guardrail (trusted values: the market snapshot) and the P2 agent
(trusted values: the tool results of the run). Rules:

- A written number matches a trusted value if that value, rounded half-up to the decimals
  the text uses, equals it (356,7 matches 356.70; 357 matches 356.7; "575 mil" matches
  575000). Signs are ignored ("bajó 0,93%" matches -0.93).
- Dates (2026-12-04, 4/12, "4 de diciembre") must be trusted dates.
- Futures position labels (MAY27, DISPO) are not numbers.

Every finding carries its span in the original text, so a caller can remove it.
"""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from app.services.brief_text import quantize

MAX_DECIMALS_CHECKED = 4

MONTH_NAMES = (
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
    rf"\b(\d{{1,2}})\s+de\s+({'|'.join(MONTH_NAMES)})(?:\s+(?:de\s+)?(\d{{4}}))?\b",
    re.IGNORECASE,
)
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_THOUSANDS_DOTS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_MACHINE_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_MIL_SUFFIX_RE = re.compile(r"\s*mil\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Finding:
    kind: Literal["cifra", "fecha"]
    start: int
    end: int
    text: str  # as written, "mil" suffix included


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


def _blank(text: str, start: int, end: int) -> str:
    """Replace a span with spaces of the same length, so later offsets stay valid."""
    return text[:start] + " " * (end - start) + text[end:]


DateParts = Callable[[re.Match[str]], tuple[int, int, int | None]]


def _date_findings(text: str, dates: set[date]) -> tuple[str, list[Finding]]:
    findings: list[Finding] = []

    def scan(pattern: re.Pattern[str], parts: DateParts, current: str) -> str:
        for match in list(pattern.finditer(current)):
            day, month, year = parts(match)
            if not _date_ok(day, month, year, dates):
                findings.append(Finding("fecha", match.start(), match.end(), match.group(0)))
            current = _blank(current, match.start(), match.end())
        return current

    text = scan(_ISO_DATE_RE, lambda m: (int(m.group(3)), int(m.group(2)), int(m.group(1))), text)
    text = scan(
        _WORD_DATE_RE,
        lambda m: (
            int(m.group(1)),
            MONTH_NAMES.index(m.group(2).lower()) + 1,
            _full_year(m.group(3)),
        ),
        text,
    )
    text = scan(
        _SLASH_DATE_RE,
        lambda m: (int(m.group(1)), int(m.group(2)), _full_year(m.group(3))),
        text,
    )
    return text, findings


def find_unbacked(text: str, values: set[Decimal], dates: set[date]) -> list[Finding]:
    """Every date, then every number, in `text` that `dates` / `values` do not back."""
    remaining, findings = _date_findings(text, dates)
    for match in _POSITION_RE.finditer(remaining):
        remaining = _blank(remaining, match.start(), match.end())
    for match in NUMBER_RE.finditer(remaining):
        value, decimals = parse_number(match.group(0))
        mil = _MIL_SUFFIX_RE.match(remaining, match.end())
        scale = 1000 if mil else 1
        if not _matches(value, decimals, scale, values):
            end = mil.end() if mil else match.end()
            findings.append(Finding("cifra", match.start(), end, text[match.start() : end]))
    return findings


def trusted_from_json(payload: Any) -> tuple[set[Decimal], set[date]]:
    """Numbers and ISO dates found anywhere in a JSON-like value, strings included."""
    values: set[Decimal] = set()
    dates: set[date] = set()

    def walk(node: Any) -> None:
        match node:
            case bool() | None:
                return
            case int() | float() | Decimal():
                values.add(abs(Decimal(str(node))))
            case str() if _MACHINE_NUMBER_RE.match(node):
                # JSON of a Decimal ("97.450"): a dot is always the decimal separator here.
                values.add(abs(Decimal(node)))
            case str():
                trusted_from_text(node, values, dates)
            case dict():
                for item in node.values():  # pyright: ignore[reportUnknownVariableType]
                    walk(item)
            case list() | tuple():
                for item in node:  # pyright: ignore[reportUnknownVariableType]
                    walk(item)
            case _:
                return

    walk(payload)
    return values, dates


def trusted_from_text(text: str, values: set[Decimal], dates: set[date]) -> None:
    """Add the numbers and ISO dates written in `text` (e.g. the user's own question)."""
    for match in _ISO_DATE_RE.finditer(text):
        try:
            dates.add(date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
        except ValueError:
            continue
    for match in NUMBER_RE.finditer(text):
        token = match.group(0)
        try:
            values.add(parse_number(token)[0])
        except ValueError:
            continue
        if _THOUSANDS_DOTS_RE.match(token) and token.count(".") == 1:
            # "1.150" in free text: thousands in Spanish, a decimal in machine text. Trust both.
            values.add(Decimal(token))


def trusted_from_json_text(raw: str) -> tuple[set[Decimal], set[date]]:
    try:
        return trusted_from_json(json.loads(raw))
    except json.JSONDecodeError:
        values: set[Decimal] = set()
        dates: set[date] = set()
        trusted_from_text(raw, values, dates)
        return values, dates
