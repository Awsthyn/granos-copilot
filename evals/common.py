"""Shared pieces of the evals: resumable cache, pacing, number matching, thresholds."""

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from app.llm.errors import QuotaExceededError
from app.services.brief_text import quantize
from app.services.number_check import NUMBER_RE, parse_number

EVALS_DIR = Path(__file__).resolve().parent
ROOT = EVALS_DIR.parent
CACHE_DIR = EVALS_DIR / ".cache"
THRESHOLDS_FILE = EVALS_DIR / "thresholds.yaml"

QUOTA_WAIT_SECONDS = 65  # free-tier limits are per minute: wait one window, then try once more


class QuotaStopError(RuntimeError):
    """The provider kept answering 429: stop now, keep what was cached, resume later."""


# --- cache ---------------------------------------------------------------------------------


def stable_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class RunKey:
    """What makes a cached LLM output reusable: same suite, provider, model and prompt."""

    suite: str
    provider: str
    model: str
    prompt_version: str

    def folder(self) -> Path:
        name = f"{self.provider}-{self.model}-{self.prompt_version}"
        return CACHE_DIR / self.suite / re.sub(r"[^A-Za-z0-9._-]", "_", name)


class CaseCache:
    """One JSON file per case. A case definition that changes gets a new file (new hash)."""

    def __init__(self, key: RunKey, fresh: bool = False) -> None:
        self.folder = key.folder()
        self.folder.mkdir(parents=True, exist_ok=True)
        if fresh:
            for old in self.folder.glob("*.json"):
                old.unlink()

    def _path(self, case_id: str, definition: Any) -> Path:
        return self.folder / f"{case_id}-{stable_hash(definition)}.json"

    def get(self, case_id: str, definition: Any) -> dict[str, Any] | None:
        path = self._path(case_id, definition)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, case_id: str, definition: Any, outcome: dict[str, Any]) -> None:
        path = self._path(case_id, definition)
        path.write_text(
            json.dumps(outcome, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )


async def call_with_quota_wait[T](
    call: Callable[[], Awaitable[T]], wait_seconds: float = QUOTA_WAIT_SECONDS
) -> T:
    """Run `call`; on a quota error wait one rate-limit window and try exactly once more."""
    try:
        return await call()
    except QuotaExceededError:
        print(f"  cuota: espero {wait_seconds:.0f} s y reintento una vez…", flush=True)
        await asyncio.sleep(wait_seconds)
        try:
            return await call()
        except QuotaExceededError as exc:
            raise QuotaStopError(str(exc)) from exc


# --- numbers -------------------------------------------------------------------------------


def to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"not a number: {value!r}") from None


def _decimals(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def number_in_text(expected: Decimal, text: str) -> bool:
    """True if `text` writes `expected`, in any usual spelling (575.000 / 575000 / 2,55).

    Signs are ignored ("-3000" may be written "pérdida de 3.000"). Rounding is accepted only
    to two decimals or more (or to the value's own decimals if it has fewer): 186.43 may not be
    written as 186.
    """
    target = abs(expected)
    needed = min(_decimals(target), 2)
    for match in NUMBER_RE.finditer(text):
        value, decimals = parse_number(match.group(0))
        mil = re.match(r"\s*mil\b", text[match.end() :], re.IGNORECASE)
        candidates = [(value, decimals, Decimal(1))]
        if mil:
            candidates.append((value, decimals, Decimal(1000)))
        for written, places, scale in candidates:
            if places < needed:
                continue
            if quantize(target / scale, places) == written:
                return True
    return False


# --- paths into tool outputs and config files ----------------------------------------------

_STEP = re.compile(r"([^.\[\]]+)|\[(\d+)\]|\[([^=\]]+)=([^\]]*)\]")


def resolve_path(data: Any, path: str) -> Any:
    """`precios[tipo=pizarra].precio`, `posiciones[0].toneladas_vendidas`, `a.b.c`."""
    current = data
    for name, index, key, wanted in _STEP.findall(path):
        if name:
            current = current[name]
        elif index:
            current = current[int(index)]
        else:
            matches = [item for item in current if str(item.get(key)) == wanted]
            if len(matches) != 1:
                raise KeyError(f"{path}: {len(matches)} items with {key}={wanted}")
            current = matches[0]
    return current


def config_value(file: str, path: str) -> Any:
    data = yaml.safe_load((ROOT / "config" / file).read_text(encoding="utf-8"))
    return resolve_path(data, path)


# --- thresholds ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Check:
    suite: str
    metric: str
    value: float | None
    bound: str  # ">= 0.90" or "<= 0.10"
    passed: bool


def load_thresholds() -> dict[str, dict[str, dict[str, float]]]:
    return yaml.safe_load(THRESHOLDS_FILE.read_text(encoding="utf-8"))


def check_thresholds(
    suite: str, metrics: dict[str, float | None], thresholds: dict[str, dict[str, float]]
) -> list[Check]:
    """Every metric with a threshold, pass or fail. A metric with no data (None) fails."""
    checks: list[Check] = []
    for metric, bound in thresholds.items():
        value = metrics.get(metric)
        if "min" in bound:
            text, ok = f">= {bound['min']:.2f}", value is not None and value >= bound["min"]
        else:
            text, ok = f"<= {bound['max']:.2f}", value is not None and value <= bound["max"]
        checks.append(Check(suite, metric, value, text, ok))
    return checks


def ratio(hits: int, total: int) -> float | None:
    return hits / total if total else None


@dataclass
class SuiteReport:
    suite: str
    provider: str
    model: str
    prompt_version: str
    casos: int
    metrics: dict[str, float | None]
    labels: dict[str, str]  # metric -> human label (Spanish)
    failures: list[str] = field(default_factory=list[str])  # "case_id: why"
    notes: list[str] = field(default_factory=list[str])
    llm_calls: int = 0
