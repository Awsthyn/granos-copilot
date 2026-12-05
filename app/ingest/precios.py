"""Price rows: validated model, CSV read/write and the granos.ar pizarra parser.

`data/precios.csv` is the reviewable, versioned price file:
    fecha,grano,tipo,plaza,posicion,precio,moneda,fuente,es_ilustrativo
`posicion` is empty for pizarra rows. Pizarra is stored in ARS/t only: the official board is
published in pesos, and the unique key (fecha, grano, tipo, plaza, posicion) holds one
currency per series (ADR-004).
"""

import csv
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CSV_FIELDS = (
    "fecha",
    "grano",
    "tipo",
    "plaza",
    "posicion",
    "precio",
    "moneda",
    "fuente",
    "es_ilustrativo",
)

GRANOSAR_FUENTE = "granos.ar (Consiagro / CAC Rosario)"
GRANOSAR_PLAZA = "Rosario"
GRANOSAR_GRANOS = ("soja", "maiz", "trigo", "girasol")

PrecioKey = tuple[date, str, str, str, str | None]


class PrecioRow(BaseModel):
    """One price observation, validated before it reaches the database."""

    model_config = ConfigDict(frozen=True)

    fecha: date
    grano: Literal["soja", "maiz", "trigo", "girasol"]
    tipo: Literal["pizarra", "futuro"]
    plaza: str = Field(min_length=1, max_length=40)
    posicion: str | None = Field(default=None, max_length=10)
    # Must be positive; plausibility against config/rangos_precios.yaml is the job of the
    # data-quality check, which audits stored data without rewriting the source's values.
    precio: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    moneda: Literal["ARS", "USD"]
    fuente: str = Field(min_length=1, max_length=120)
    es_ilustrativo: bool

    @field_validator("posicion", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _posicion_matches_tipo(self) -> "PrecioRow":
        if self.tipo == "pizarra" and self.posicion is not None:
            raise ValueError("pizarra prices have no posicion")
        if self.tipo == "futuro" and self.posicion is None:
            raise ValueError("futures prices need a posicion (e.g. MAY27)")
        return self

    @property
    def key(self) -> PrecioKey:
        return (self.fecha, self.grano, self.tipo, self.plaza, self.posicion)


class PriceFileError(ValueError):
    """A price file row failed validation; carries the line number."""


def read_precios_csv(path: Path) -> list[PrecioRow]:
    """Read and validate every row; the first invalid row aborts with its line number."""
    rows: list[PrecioRow] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = set(CSV_FIELDS) - set(reader.fieldnames or ())
        if missing:
            raise PriceFileError(f"{path.name}: missing columns {sorted(missing)}")
        for line, record in enumerate(reader, start=2):
            try:
                rows.append(PrecioRow.model_validate(record))
            except ValidationError as exc:
                fields = ", ".join(".".join(map(str, e["loc"])) or "row" for e in exc.errors())
                raise PriceFileError(f"{path.name}:{line}: invalid {fields}") from None
    return rows


def merge_rows(existing: Iterable[PrecioRow], new: Iterable[PrecioRow]) -> list[PrecioRow]:
    """Union by key; `new` wins on conflicts. Sorted for stable diffs."""
    merged = {row.key: row for row in existing}
    merged.update({row.key: row for row in new})
    return sorted(
        merged.values(), key=lambda r: (r.fecha, r.tipo, r.grano, r.plaza, r.posicion or "")
    )


def write_precios_csv(path: Path, rows: Iterable[PrecioRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "fecha": row.fecha.isoformat(),
                    "grano": row.grano,
                    "tipo": row.tipo,
                    "plaza": row.plaza,
                    "posicion": row.posicion or "",
                    "precio": f"{row.precio:.2f}",
                    "moneda": row.moneda,
                    "fuente": row.fuente,
                    "es_ilustrativo": "true" if row.es_ilustrativo else "false",
                }
            )


class _Rueda(BaseModel):
    fecha: date
    soja: Decimal | None = None
    maiz: Decimal | None = None
    trigo: Decimal | None = None
    girasol: Decimal | None = None


class _HistoricoData(BaseModel):
    unidad: str
    serie: list[_Rueda]


class _Historico(BaseModel):
    data: _HistoricoData


class _GranoHoy(BaseModel):
    usd_tn: Decimal | None = None


class _PizarraData(BaseModel):
    fecha: date
    granos: dict[str, _GranoHoy]


class _Pizarra(BaseModel):
    data: _PizarraData


def parse_granosar_historico(payload: object) -> list[PrecioRow]:
    """Pizarra rows (ARS/t, Rosario) from `/pizarra/historico`. `null` = no quote that day.

    Values are kept exactly as published, even implausible ones: `check` flags them.
    """
    data = _Historico.model_validate(payload).data
    if data.unidad != "ARS/tn":
        raise ValueError(f"unexpected granos.ar unit {data.unidad!r}, expected 'ARS/tn'")
    rows: list[PrecioRow] = []
    for rueda in data.serie:
        for grano in GRANOSAR_GRANOS:
            value: Decimal | None = getattr(rueda, grano)
            if value is None:
                continue
            rows.append(
                PrecioRow(
                    fecha=rueda.fecha,
                    grano=grano,
                    tipo="pizarra",
                    plaza=GRANOSAR_PLAZA,
                    precio=value,
                    moneda="ARS",
                    fuente=GRANOSAR_FUENTE,
                    es_ilustrativo=False,
                )
            )
    return rows


def parse_granosar_pizarra_usd(payload: object) -> tuple[date, dict[str, Decimal]]:
    """Latest session date and USD/t per grain from `/pizarra` (used for a sanity print)."""
    data = _Pizarra.model_validate(payload).data
    prices = {
        grano: values.usd_tn
        for grano, values in data.granos.items()
        if grano in GRANOSAR_GRANOS and values.usd_tn is not None
    }
    return data.fecha, prices


# --- reviewed exclusions -------------------------------------------------------------------

EXCLUSIONS_FILE = Path(__file__).resolve().parents[2] / "config" / "precios_excluidos.yaml"


class ExcludedPrice(BaseModel):
    """A published price reviewed as a source error. Keeps the published value for audit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fecha: date
    grano: Literal["soja", "maiz", "trigo", "girasol"]
    tipo: Literal["pizarra", "futuro"]
    plaza: str = Field(min_length=1)
    posicion: str | None = None
    valor_publicado: Decimal
    moneda: Literal["ARS", "USD"]
    fuente: str = Field(min_length=1)
    motivo: str = Field(min_length=1)
    revisado_on: date

    @property
    def key(self) -> PrecioKey:
        return (self.fecha, self.grano, self.tipo, self.plaza, self.posicion)


class _Exclusions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    excluded: list[ExcludedPrice]


def load_exclusions(path: Path = EXCLUSIONS_FILE) -> list[ExcludedPrice]:
    raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    return _Exclusions.model_validate(raw).excluded


def drop_excluded(
    rows: Iterable[PrecioRow], exclusions: Iterable[ExcludedPrice]
) -> tuple[list[PrecioRow], int]:
    """Rows without the excluded keys, and how many were dropped."""
    keys = {e.key for e in exclusions}
    all_rows = list(rows)
    kept = [row for row in all_rows if row.key not in keys]
    return kept, len(all_rows) - len(kept)
