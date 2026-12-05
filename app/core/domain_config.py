"""Loaders for the domain value files in `config/`, validated with Pydantic.

CLAUDE.md: domain values are never invented; every file cites its source document, version
and page. A file that does not is rejected here, and the API refuses to start, with a message
naming the file and the missing field.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

MERMAS_FILE = "mermas_humedad.yaml"
CONTRATOS_FILE = "contratos_futuros.yaml"
RANGOS_FILE = "rangos_precios.yaml"

NonEmpty = Annotated[str, Field(min_length=1)]
Page = Annotated[int, Field(ge=1)]
Grain = Literal["soja", "maiz", "trigo", "girasol"]


class DomainConfigError(RuntimeError):
    """A domain config file is missing, unreadable or lacks a required citation."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- mermas_humedad.yaml -------------------------------------------------------------------


class NormSource(_Strict):
    publisher: NonEmpty
    url: NonEmpty
    retrieved_on: date
    file: NonEmpty


class ReceiptTolerance(_Strict):
    moisture_pct: float = Field(gt=0, lt=100)
    page: Page
    section: NonEmpty


class HandlingShrink(_Strict):
    pct: float = Field(ge=0, lt=100)
    page: Page


class DryingShrinkTable(_Strict):
    pages: list[Page] = Field(min_length=1)
    rows: list[tuple[float, float]] = Field(min_length=1)

    @model_validator(mode="after")
    def _rows_are_ordered(self) -> "DryingShrinkTable":
        moistures = [moisture for moisture, _ in self.rows]
        if moistures != sorted(set(moistures)):
            raise ValueError("rows must be sorted by moisture without repeats")
        if any(shrink < 0 for _, shrink in self.rows):
            raise ValueError("drying shrink cannot be negative")
        return self


class GrainShrink(_Strict):
    standard: NonEmpty
    version: NonEmpty
    source: NormSource
    receipt_tolerance: ReceiptTolerance
    handling_shrink: HandlingShrink
    drying_shrink_table: DryingShrinkTable


class MermasConfig(_Strict):
    schema_version: Literal[1]
    grains: dict[Grain, GrainShrink] = Field(min_length=1)


# --- contratos_futuros.yaml ----------------------------------------------------------------


class RulebookSource(_Strict):
    document: NonEmpty
    version: NonEmpty
    url: NonEmpty
    retrieved_on: date
    file: NonEmpty
    page: Page


class FuturesContract(_Strict):
    name: NonEmpty
    market: NonEmpty
    underlying: NonEmpty
    underlying_section: NonEmpty
    contract_size_t: float = Field(gt=0)
    contract_size_section: NonEmpty
    quote_currency: Literal["USD", "ARS"]
    quote_unit: NonEmpty
    quote_section: NonEmpty
    series: NonEmpty
    series_section: NonEmpty
    last_trading_day: NonEmpty
    last_trading_day_section: NonEmpty
    settlement: NonEmpty
    settlement_section: NonEmpty
    cash_flows: NonEmpty
    cash_flows_section: NonEmpty
    set_by_circular: list[NonEmpty]
    source: RulebookSource


class ContratosConfig(_Strict):
    schema_version: Literal[1]
    contracts: dict[Grain, FuturesContract] = Field(min_length=1)


# --- rangos_precios.yaml -------------------------------------------------------------------


class RangeSource(_Strict):
    description: NonEmpty
    url: NonEmpty
    publisher: NonEmpty
    retrieved_on: date
    note: str | None = None


class PriceRange(_Strict):
    grano: Grain
    moneda: Literal["ARS", "USD"]
    observed: tuple[float, float]
    min: float = Field(gt=0)
    max: float = Field(gt=0)

    @model_validator(mode="after")
    def _band_contains_observed(self) -> "PriceRange":
        low, high = self.observed
        if not self.min <= low <= high <= self.max:
            raise ValueError("expected min <= observed[0] <= observed[1] <= max")
        return self


class RangosConfig(_Strict):
    schema_version: Literal[1]
    method: NonEmpty
    sources: dict[Literal["ars", "usd"], RangeSource]
    ranges: list[PriceRange] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_range_per_grain_and_currency(self) -> "RangosConfig":
        keys = [(r.grano, r.moneda) for r in self.ranges]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate (grano, moneda) range")
        return self


class DomainConfig(_Strict):
    mermas: MermasConfig
    contratos: ContratosConfig
    rangos: RangosConfig


# --- loading -------------------------------------------------------------------------------


def _format_errors(path: Path, exc: ValidationError) -> str:
    lines = [f"{path.name} is invalid (every entry needs its source, version and page):"]
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


def _load[T: BaseModel](path: Path, model: type[T]) -> T:
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DomainConfigError(f"missing domain config file: {path}") from exc
    except yaml.YAMLError as exc:
        raise DomainConfigError(f"{path.name} is not valid YAML: {exc}") from exc
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise DomainConfigError(_format_errors(path, exc)) from None


def load_mermas(config_dir: Path = CONFIG_DIR) -> MermasConfig:
    return _load(config_dir / MERMAS_FILE, MermasConfig)


def load_contratos(config_dir: Path = CONFIG_DIR) -> ContratosConfig:
    return _load(config_dir / CONTRATOS_FILE, ContratosConfig)


def load_rangos(config_dir: Path = CONFIG_DIR) -> RangosConfig:
    return _load(config_dir / RANGOS_FILE, RangosConfig)


def load_domain_config(config_dir: Path = CONFIG_DIR) -> DomainConfig:
    """Load and validate every domain file; raises DomainConfigError with a clear message."""
    return DomainConfig(
        mermas=load_mermas(config_dir),
        contratos=load_contratos(config_dir),
        rangos=load_rangos(config_dir),
    )


@lru_cache
def get_domain_config() -> DomainConfig:
    """Process-wide domain config, loaded once from `CONFIG_DIR`."""
    return load_domain_config(CONFIG_DIR)
