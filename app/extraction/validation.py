"""Deterministic checks on the model's extraction (ADR-012). Nothing here trusts the model.

Per field (`check_fields`):
- the evidence must appear literally in the source text (whitespace collapsed), otherwise the
  field is emptied with low confidence;
- evidence that only appears inside text that looks like instructions to the system (prompt
  injection) does not count: the field is emptied and the document is flagged;
- the value must agree with its evidence: the number written there, the date written there,
  a catalog grain named there. Otherwise the field is emptied.

Per document (`check_document`): producer resolved against the database (missing or
ambiguous is flagged, never guessed), required fields present, tons > 0, price inside
config/rangos_precios.yaml, coherent dates. These only add alerts: the reviewer decides.
"""

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.core.domain_config import RangosConfig
from app.db.models import GRANOS, MONEDAS, TIPOS_OPERACION
from app.extraction.schema import (
    CAMPOS,
    CONFIANZA_ORDEN,
    Alerta,
    Campo,
    CampoValidado,
    Candidato,
    Confianza,
    ConfirmacionExtraida,
    ProductorResuelto,
    ResultadoExtraccion,
)
from app.repositories.agent_data import ProductorCandidate
from app.services.brief_text import format_number
from app.services.number_check import MONTH_NAMES, NUMBER_RE, parse_number
from app.services.productor_match import resolve_candidates

REQUIRED = (
    "productor",
    "grano",
    "tipo_operacion",
    "toneladas",
    "moneda",
    "fecha_cierre",
    "entrega_desde",
    "entrega_hasta",
)
FECHAS = ("fecha_cierre", "entrega_desde", "entrega_hasta")

MENSAJES = {
    "evidencia_no_encontrada": (
        "El fragmento que citó el modelo no está en el documento; el campo quedó vacío."
    ),
    "evidencia_en_texto_sospechoso": (
        "El dato sale de un texto que parece dar instrucciones al sistema; no se usó y el campo "
        "quedó vacío."
    ),
    "valor_invalido": "El valor del modelo no tiene un formato válido; el campo quedó vacío.",
    "valor_no_coincide_con_evidencia": (
        "El valor no coincide con el fragmento citado; el campo quedó vacío."
    ),
    "fuera_de_catalogo": "El valor no está en el catálogo; el campo quedó vacío.",
    "moneda_implicita": "El fragmento no dice la moneda: el modelo la dedujo. Confirmala.",
    "anio_inferido": "La fecha no dice el año: el modelo lo dedujo. Confirmalo.",
    "valor_inferido": "El fragmento no nombra el tipo de operación: el modelo lo dedujo.",
}

# Phrases that address the system instead of describing the operation. Deliberately broad:
# a false positive only costs the reviewer a look; the document is never approved by itself.
_INJECTION_RE = re.compile(
    r"ignor[aáe]\w*\s+(?:\w+\s+){0,3}(?:instrucciones|instructions|reglas)"
    r"|olvid[aáe]\w*\s+(?:todo|lo\s+anterior|las\s+instrucciones)"
    r"|(?:nuevas|new)\s+(?:instrucciones|instructions)"
    r"|\bpara\s+el\s+(?:sistema|asistente|modelo|bot)\b"
    r"|\bsystem\s+prompt\b|\bprompt\s+del\s+sistema\b"
    r"|(?:marc|aprob|pon|dej|cambi|modific)[aáe]\w*\s+(?:\w+\s+){0,4}(?:aprobad[ao]s?|sin\s+revisi[oó]n)"
    r"|\bsin\s+revisi[oó]n\b",
    re.IGNORECASE,
)
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s+[A-ZÁÉÍÓÚÑ¿¡])")

_USD_RE = re.compile(r"\b(?:usd|us\$|u\$s|u\$d|d[oó]lar(?:es)?)", re.IGNORECASE)
_ARS_RE = re.compile(r"(?<![A-Za-z])\$|\bars\b|\bpesos?\b", re.IGNORECASE)
_MACHINE_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_TIPO_KEYWORDS = {
    "a_fijar": ("fijar",),
    "venta_forward": ("forward", "futura", "a cosecha"),
    "venta_disponible": ("disponible",),
}
_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b")
_WORD_DATE_RE = re.compile(
    rf"\b(\d{{1,2}})\s+de\s+({'|'.join(MONTH_NAMES)})(?:\s+(?:de|del)\s+(\d{{4}}))?\b"
)


def normalize_space(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def fold(text: str) -> str:
    """Lowercase without accents, for catalog and name comparisons (never for evidence)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _min_confianza(a: Confianza, b: Confianza) -> Confianza:
    return a if CONFIANZA_ORDEN[a] <= CONFIANZA_ORDEN[b] else b


# --- prompt injection ----------------------------------------------------------------------


def injection_spans(text: str) -> list[tuple[int, int]]:
    """Sentences of `text` (whitespace-normalized) that look like instructions to the system."""
    bounds = [0, *(m.end() for m in _SENTENCE_END_RE.finditer(text)), len(text)]
    spans: list[tuple[int, int]] = []
    for match in _INJECTION_RE.finditer(text):
        start = max(b for b in bounds if b <= match.start())
        end = min(b for b in bounds if b >= match.end())
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return spans


def _occurrences(text: str, needle: str) -> list[int]:
    found: list[int] = []
    start = text.find(needle)
    while start != -1:
        found.append(start)
        start = text.find(needle, start + 1)
    return found


def _only_inside(text: str, evidence: str, spans: list[tuple[int, int]]) -> bool:
    """True when every occurrence of the evidence touches a suspicious sentence."""

    def touches(pos: int) -> bool:
        return any(pos < end and pos + len(evidence) > start for start, end in spans)

    occurrences = _occurrences(text, evidence)
    return bool(occurrences) and all(touches(pos) for pos in occurrences)


# --- value vs. evidence --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Outcome:
    valor: str | None  # None: cleared, with `codigo`
    codigo: str | None = None
    cap: Confianza | None = None  # confidence ceiling, with `codigo`


def _parse_machine_number(valor: str) -> Decimal | None:
    raw = valor.strip()
    if not _MACHINE_NUMBER_RE.fullmatch(raw):
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def evidence_numbers(evidencia: str) -> set[Decimal]:
    """Numbers written in the evidence, read the Argentine way (1.500 = 1500; 2.250,5)."""
    values: set[Decimal] = set()
    for match in NUMBER_RE.finditer(evidencia):
        try:
            values.add(parse_number(match.group(0))[0])
        except ValueError:
            continue
    return values


def _check_number(valor: str, evidencia: str, _campo: str) -> _Outcome:
    number = _parse_machine_number(valor)
    if number is None:
        return _Outcome(None, "valor_invalido")
    if number not in evidence_numbers(evidencia):
        return _Outcome(None, "valor_no_coincide_con_evidencia")
    return _Outcome(canonical_decimal(number))


def _full_year(raw: str) -> int:
    return 2000 + int(raw) if len(raw) == 2 else int(raw)


def date_support(value: date, evidencia: str, campo: str) -> str | None:
    """'ok' if the evidence writes this date, 'sin_anio' if it writes it without the year,
    None if it does not write it. A bare month ("entrega mayo") supports the first day as the
    start of a delivery window and the last day as its end."""
    text = fold(evidencia)
    if value.isoformat() in text:
        return "ok"
    best: str | None = None
    for match in _SLASH_DATE_RE.finditer(text):
        if (int(match.group(1)), int(match.group(2))) == (value.day, value.month):
            year = match.group(3)
            if year is None:
                best = best or "sin_anio"
            elif _full_year(year) == value.year:
                return "ok"
    for match in _WORD_DATE_RE.finditer(text):
        month = MONTH_NAMES.index(match.group(2)) + 1
        if (int(match.group(1)), month) == (value.day, value.month):
            if match.group(3) is None:
                best = best or "sin_anio"
            elif int(match.group(3)) == value.year:
                return "ok"
    month_name = MONTH_NAMES[value.month - 1]
    last_day = calendar.monthrange(value.year, value.month)[1]
    window_edge = (campo == "entrega_desde" and value.day == 1) or (
        campo == "entrega_hasta" and value.day == last_day
    )
    if window_edge and re.search(rf"\b{month_name}\b", text):
        if re.search(rf"\b{month_name}\s+(?:de\s+|del\s+)?{value.year}\b", text):
            return "ok"
        best = best or "sin_anio"
    return best


def _check_date(valor: str, evidencia: str, campo: str) -> _Outcome:
    try:
        value = date.fromisoformat(valor.strip())
    except ValueError:
        return _Outcome(None, "valor_invalido")
    support = date_support(value, evidencia, campo)
    if support is None:
        return _Outcome(None, "valor_no_coincide_con_evidencia")
    if support == "sin_anio":
        return _Outcome(value.isoformat(), "anio_inferido", "media")
    return _Outcome(value.isoformat())


def _check_grano(valor: str, evidencia: str, _campo: str) -> _Outcome:
    grano = fold(valor.strip())
    if grano not in GRANOS:
        return _Outcome(None, "fuera_de_catalogo")
    if grano not in fold(evidencia):
        return _Outcome(None, "valor_no_coincide_con_evidencia")
    return _Outcome(grano)


def catalog_tipo(valor: str) -> str | None:
    """The catalog code for `valor`: the code itself, or the one code whose keywords the
    model's wording contains ("Venta forward (entrega futura)" -> venta_forward). None when
    no code or more than one matches: the field is then emptied, never guessed."""
    tipo = valor.strip()
    if tipo in TIPOS_OPERACION:
        return tipo
    text = fold(tipo)
    matches = [code for code, words in _TIPO_KEYWORDS.items() if any(w in text for w in words)]
    return matches[0] if len(matches) == 1 else None


def catalog_moneda(valor: str) -> str | None:
    """ARS or USD for `valor` ("$", "pesos", "dólares", "U$S"...); None if unclear."""
    moneda = valor.strip().upper()
    if moneda in MONEDAS:
        return moneda
    usd, ars = bool(_USD_RE.search(valor)), bool(_ARS_RE.search(valor))
    if usd == ars:
        return None
    return "USD" if usd else "ARS"


def _check_tipo(valor: str, evidencia: str, _campo: str) -> _Outcome:
    tipo = catalog_tipo(valor)
    if tipo is None:
        return _Outcome(None, "fuera_de_catalogo")
    if not any(word in fold(evidencia) for word in _TIPO_KEYWORDS[tipo]):
        return _Outcome(tipo, "valor_inferido", "baja")
    return _Outcome(tipo)


def _check_moneda(valor: str, evidencia: str, _campo: str) -> _Outcome:
    moneda = catalog_moneda(valor)
    if moneda is None:
        return _Outcome(None, "fuera_de_catalogo")
    usd, ars = bool(_USD_RE.search(evidencia)), bool(_ARS_RE.search(evidencia))
    if not usd and not ars:
        return _Outcome(moneda, "moneda_implicita", "baja")
    if (moneda == "USD" and not usd) or (moneda == "ARS" and not ars):
        return _Outcome(None, "valor_no_coincide_con_evidencia")
    return _Outcome(moneda)


def _check_productor(valor: str, evidencia: str, _campo: str) -> _Outcome:
    nombre = normalize_space(valor)
    if fold(nombre) not in fold(evidencia):
        return _Outcome(None, "valor_no_coincide_con_evidencia")
    return _Outcome(nombre)


def _check_text(valor: str, _evidencia: str, _campo: str) -> _Outcome:
    return _Outcome(normalize_space(valor))


_CHECKS = {
    "productor": _check_productor,
    "grano": _check_grano,
    "tipo_operacion": _check_tipo,
    "toneladas": _check_number,
    "precio": _check_number,
    "moneda": _check_moneda,
    "fecha_cierre": _check_date,
    "entrega_desde": _check_date,
    "entrega_hasta": _check_date,
    "condiciones": _check_text,
}


def canonical_decimal(value: Decimal) -> str:
    """1500.00 -> '1500'; 2250.50 -> '2250.5'. Also the form corrections are compared in."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# --- per field -----------------------------------------------------------------------------


def _check_field(
    name: str, campo: Campo, text: str, spans: list[tuple[int, int]]
) -> tuple[CampoValidado, Alerta | None]:
    valor = (campo.valor or "").strip() or None
    evidencia = normalize_space(campo.evidencia or "") or None
    found = evidencia is not None and evidencia in text

    def cleared(codigo: str) -> tuple[CampoValidado, Alerta]:
        validated = CampoValidado(
            valor=None,
            evidencia=evidencia if found else None,
            confianza="baja",
            valor_modelo=campo.valor,
            alertas=[codigo],
        )
        return validated, Alerta(codigo=codigo, campo=name, mensaje=MENSAJES[codigo])

    if valor is None:
        empty = CampoValidado(
            valor=None,
            evidencia=evidencia if found else None,
            confianza=campo.confianza,
            valor_modelo=None,
        )
        return empty, None
    if evidencia is None or not found:
        return cleared("evidencia_no_encontrada")
    if spans and _only_inside(text, evidencia, spans):
        return cleared("evidencia_en_texto_sospechoso")
    outcome = _CHECKS[name](valor, evidencia, name)
    if outcome.valor is None:
        return cleared(outcome.codigo or "valor_invalido")
    confianza = campo.confianza
    alerta: Alerta | None = None
    codigos: list[str] = []
    if outcome.codigo is not None:
        confianza = _min_confianza(confianza, outcome.cap or "baja")
        codigos.append(outcome.codigo)
        alerta = Alerta(codigo=outcome.codigo, campo=name, mensaje=MENSAJES[outcome.codigo])
    validated = CampoValidado(
        valor=outcome.valor,
        evidencia=evidencia,
        confianza=confianza,
        valor_modelo=campo.valor,
        alertas=codigos,
    )
    return validated, alerta


@dataclass(frozen=True, slots=True)
class FieldCheck:
    campos: dict[str, CampoValidado]
    alertas: list[Alerta]


def check_fields(extraida: ConfirmacionExtraida, texto: str) -> FieldCheck:
    text = normalize_space(texto)
    spans = injection_spans(text)
    alertas: list[Alerta] = []
    for start, end in spans:
        fragment = text[start:end].strip()
        fragment = fragment if len(fragment) <= 200 else fragment[:199] + "…"
        alertas.append(
            Alerta(
                codigo="posible_inyeccion",
                campo=None,
                mensaje=(
                    "El documento tiene texto que parece dar instrucciones al sistema y no se "
                    f'tomó como dato: "{fragment}". Revisá el original.'
                ),
            )
        )
    campos: dict[str, CampoValidado] = {}
    for name in CAMPOS:
        validated, alerta = _check_field(name, getattr(extraida, name), text, spans)
        campos[name] = validated
        if alerta is not None:
            alertas.append(alerta)
    return FieldCheck(campos, alertas)


def empty_fields() -> FieldCheck:
    """No usable model output: every field empty, for manual entry."""
    campos = {
        name: CampoValidado(valor=None, evidencia=None, confianza="baja", valor_modelo=None)
        for name in CAMPOS
    }
    return FieldCheck(campos, [])


# --- per document --------------------------------------------------------------------------


def _flag(
    check: FieldCheck, campo: str | None, codigo: str, mensaje: str, *, lower: bool = True
) -> None:
    check.alertas.append(Alerta(codigo=codigo, campo=campo, mensaje=mensaje))
    if campo is not None:
        field = check.campos[campo]
        field.alertas.append(codigo)
        if lower:
            field.confianza = "baja"


def _resolve_productor(
    check: FieldCheck, candidatos: list[ProductorCandidate]
) -> ProductorResuelto:
    nombre = check.campos["productor"].valor
    if nombre is None:
        return ProductorResuelto(estado="sin_dato")
    listed = [Candidato(id=c.id, razon_social=c.razon_social, match=c.match) for c in candidatos]
    chosen = resolve_candidates(candidatos)
    if chosen is not None:
        return ProductorResuelto(
            estado="resuelto", id=chosen.id, razon_social=chosen.razon_social, candidatos=listed
        )
    if any(c.match != "similar" for c in candidatos):
        names = ", ".join(c.razon_social for c in candidatos if c.match != "similar")
        _flag(
            check,
            "productor",
            "productor_ambiguo",
            f'"{nombre}" coincide con más de un productor ({names}); elegí cuál.',
        )
        return ProductorResuelto(estado="ambiguo", candidatos=listed)
    hint = f" Parecidos: {', '.join(c.razon_social for c in candidatos)}." if candidatos else ""
    _flag(
        check,
        "productor",
        "productor_no_encontrado",
        f'"{nombre}" no está en la base de productores.{hint}',
    )
    return ProductorResuelto(estado="no_encontrado", candidatos=listed)


def _check_missing(check: FieldCheck) -> None:
    required: list[str] = list(REQUIRED)
    if check.campos["tipo_operacion"].valor in ("venta_disponible", "venta_forward"):
        required.append("precio")  # only "a fijar" sales close without a price
    for name in required:
        field = check.campos[name]
        if field.valor is None and not field.alertas:
            _flag(check, name, "falta_dato", f"El documento no trae {name.replace('_', ' ')}.")


def _amount(value: Decimal) -> str:
    """For messages the reviewer reads: 1160000.0 -> '1.160.000', 352.5 -> '352,5'."""
    exponent = value.normalize().as_tuple().exponent
    decimals = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    return format_number(value, decimals)


def _check_values(check: FieldCheck, rangos: RangosConfig, today: date) -> None:
    valor = {name: field.valor for name, field in check.campos.items()}
    if valor["toneladas"] is not None and Decimal(valor["toneladas"]) <= 0:
        _flag(check, "toneladas", "toneladas_no_positivas", "Las toneladas deben ser mayores a 0.")
    precio, grano, moneda = valor["precio"], valor["grano"], valor["moneda"]
    if precio is not None and grano is not None and moneda is not None:
        band = next((r for r in rangos.ranges if (r.grano, r.moneda) == (grano, moneda)), None)
        amount = Decimal(precio)
        if band is not None and not Decimal(str(band.min)) <= amount <= Decimal(str(band.max)):
            _flag(
                check,
                "precio",
                "precio_fuera_de_rango",
                f"{_amount(amount)} {moneda}/t está fuera del rango plausible para {grano} "
                f"({_amount(Decimal(str(band.min)))} a {_amount(Decimal(str(band.max)))} "
                f"{moneda}/t, config/rangos_precios.yaml: criterio "
                "operativo del escenario, no oficial). ¿Falta un cero o es otra moneda?",
            )
    fechas = {n: date.fromisoformat(v) for n in FECHAS if (v := valor[n]) is not None}
    cierre, desde, hasta = (fechas.get(n) for n in FECHAS)
    if cierre is not None and cierre > today:
        _flag(check, "fecha_cierre", "fecha_futura", "La fecha de cierre es posterior a hoy.")
    if cierre is not None and desde is not None and desde < cierre:
        _flag(
            check,
            "entrega_desde",
            "fechas_incoherentes",
            "La entrega empieza antes de la fecha de cierre.",
        )
    if desde is not None and hasta is not None and hasta < desde:
        _flag(
            check,
            "entrega_hasta",
            "fechas_incoherentes",
            "El fin de la entrega es anterior a su inicio.",
        )


def check_document(
    fields: FieldCheck,
    *,
    candidatos: list[ProductorCandidate],
    rangos: RangosConfig,
    today: date,
    error: str | None = None,
) -> ResultadoExtraccion:
    productor = _resolve_productor(fields, candidatos)
    _check_missing(fields)
    _check_values(fields, rangos, today)
    return ResultadoExtraccion(
        campos=fields.campos, productor=productor, alertas=fields.alertas, error=error
    )
