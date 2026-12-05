"""MAGyP crop estimates (estimaciones agrícolas) CSV parser.

Source: Ministerio de Agricultura, Ganadería y Pesca, "Estimaciones agrícolas" open dataset
(public), downloaded to `data/raw/estimaciones-agricolas.csv` (gitignored: ~160k rows, every
crop). Only the crops the brokerage trades are loaded, to stay well inside Neon's free tier.
"""

import csv
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_CSV = Path("data/raw/estimaciones-agricolas.csv")

# Crop labels exactly as the dataset writes them.
CULTIVOS = frozenset({"soja total", "soja 1ra", "soja 2da", "maíz", "trigo total", "girasol"})

NUMERIC_FIELDS = (
    "superficie_sembrada_ha",
    "superficie_cosechada_ha",
    "produccion_tm",
    "rendimiento_kgxha",
)


class EstimacionRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    cultivo: str = Field(min_length=1, max_length=40)
    campania: str = Field(pattern=r"^\d{4}/\d{4}$")
    provincia: str = Field(min_length=1, max_length=60)
    provincia_id: str = Field(pattern=r"^\d{2}$")
    departamento: str = Field(min_length=1, max_length=80)
    departamento_id: str = Field(pattern=r"^\d{5}$")
    superficie_sembrada_ha: Decimal | None = Field(default=None, ge=0)
    superficie_cosechada_ha: Decimal | None = Field(default=None, ge=0)
    produccion_tm: Decimal | None = Field(default=None, ge=0)
    rendimiento_kgxha: Decimal | None = Field(default=None, ge=0)

    @field_validator(*NUMERIC_FIELDS, mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if value in ("", "NA", "SD", "s/d"):
                return None
            try:
                return Decimal(value)
            except InvalidOperation:
                raise ValueError(f"not a number: {value!r}") from None
        return value

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.cultivo, self.campania, self.provincia_id, self.departamento_id)


def iter_estimaciones(path: Path, cultivos: frozenset[str] = CULTIVOS) -> Iterator[EstimacionRow]:
    """Validated rows for the selected crops; other crops are skipped."""
    with path.open(encoding="utf-8", newline="") as handle:
        for line, record in enumerate(csv.DictReader(handle), start=2):
            if record.get("cultivo") not in cultivos:
                continue
            try:
                yield EstimacionRow.model_validate(record)
            except ValueError as exc:
                raise ValueError(f"{path.name}:{line}: {exc}") from None
