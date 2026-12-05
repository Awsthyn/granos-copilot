"""A3 Mercados REST API (reMarkets environment): daily futures settlement prices.

The API only exposes the *current* settlement price (`SE` entry); there is no settlement
history, so this has to run once per trading day after the close (ADR-005).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx2
from pydantic import BaseModel, Field

from app.core.config import Settings

MARKET_ID = "ROFX"
PLAZA = "Rosario"
FUENTE = "A3 Mercados (vía API reMarkets)"

# Rosario USD futures, e.g. SOJ.ROS/MAY27 or SOJ.ROS/DISPO. Options and spreads carry extra
# tokens (strike, `-`), so the anchored pattern leaves them out.
SYMBOL_RE = re.compile(r"^(SOJ|MAI|TRI)\.ROS/([A-Z]{3}\d{2}|DISPO)$")
GRANO_POR_PREFIJO = {"SOJ": "soja", "MAI": "maiz", "TRI": "trigo"}


class A3Error(RuntimeError):
    """The A3 API refused a request or answered something unexpected."""


@dataclass(frozen=True, slots=True)
class Ajuste:
    """One settlement price (precio de ajuste) for one futures position."""

    symbol: str
    grano: str
    posicion: str
    fecha: date
    precio: Decimal


def parse_symbol(symbol: str) -> tuple[str, str] | None:
    """`SOJ.ROS/MAY27` -> ("soja", "MAY27"); None for symbols that are not Rosario futures."""
    match = SYMBOL_RE.match(symbol)
    if match is None:
        return None
    return GRANO_POR_PREFIJO[match.group(1)], match.group(2)


class _InstrumentId(BaseModel):
    symbol: str


class _Instrument(BaseModel):
    instrument_id: _InstrumentId = Field(alias="instrumentId")


class _Instruments(BaseModel):
    instruments: list[_Instrument] = Field(default_factory=list[_Instrument])


class _SettlementEntry(BaseModel):
    price: Decimal | None = None
    date: int | None = None  # epoch milliseconds


class _MarketData(BaseModel):
    settlement: _SettlementEntry | None = Field(default=None, alias="SE")


class _MarketDataResponse(BaseModel):
    status: str
    market_data: _MarketData | None = Field(default=None, alias="marketData")


def futures_symbols(instruments_payload: object) -> list[str]:
    """Rosario futures symbols from an `/rest/instruments/all` response, sorted."""
    instruments = _Instruments.model_validate(instruments_payload).instruments
    return sorted(
        {i.instrument_id.symbol for i in instruments if parse_symbol(i.instrument_id.symbol)}
    )


def parse_settlement(symbol: str, marketdata_payload: object) -> Ajuste | None:
    """Settlement from a `/rest/marketdata/get?entries=SE` response; None when absent."""
    response = _MarketDataResponse.model_validate(marketdata_payload)
    if response.status != "OK":
        raise A3Error(f"marketdata for {symbol} answered {response.status!r}")
    parsed = parse_symbol(symbol)
    if parsed is None:
        raise A3Error(f"not a Rosario futures symbol: {symbol}")
    se = response.market_data.settlement if response.market_data else None
    if se is None or se.price is None or se.date is None:
        return None
    grano, posicion = parsed
    # `date` is epoch milliseconds stamped at UTC midnight of the session day.
    fecha = datetime.fromtimestamp(se.date / 1000, tz=UTC).date()
    return Ajuste(symbol=symbol, grano=grano, posicion=posicion, fecha=fecha, precio=se.price)


class A3Client:
    """Minimal client: token auth, instrument list, settlement per symbol."""

    def __init__(self, settings: Settings, http: httpx2.AsyncClient) -> None:
        if not settings.a3_username or settings.a3_password is None:
            raise A3Error("Set A3_USERNAME and A3_PASSWORD (see .env.example)")
        self._settings = settings
        self._http = http
        self._token: str | None = None

    @property
    def _base(self) -> str:
        return self._settings.a3_base_url.rstrip("/")

    async def _auth_headers(self) -> dict[str, str]:
        if self._token is None:
            password = self._settings.a3_password
            assert password is not None
            response = await self._http.post(
                f"{self._base}/auth/getToken",
                headers={
                    "X-Username": self._settings.a3_username or "",
                    "X-Password": password.get_secret_value(),
                },
            )
            token = response.headers.get("X-Auth-Token")
            if response.status_code != 200 or not token:
                # Never include the response body: it may echo credentials.
                raise A3Error(f"authentication failed (HTTP {response.status_code})")
            self._token = token
        return {"X-Auth-Token": self._token}

    async def _get_json(self, path: str, params: dict[str, str] | None = None) -> object:
        response = await self._http.get(
            f"{self._base}{path}", params=params, headers=await self._auth_headers()
        )
        if response.status_code != 200:
            raise A3Error(f"GET {path} answered HTTP {response.status_code}")
        return response.json()

    async def list_futures(self) -> list[str]:
        return futures_symbols(await self._get_json("/rest/instruments/all"))

    async def settlement(self, symbol: str) -> Ajuste | None:
        payload = await self._get_json(
            "/rest/marketdata/get",
            {"marketId": MARKET_ID, "symbol": symbol, "entries": "SE"},
        )
        return parse_settlement(symbol, payload)

    async def settlements(self, symbols: Iterable[str]) -> list[Ajuste]:
        result: list[Ajuste] = []
        for symbol in symbols:
            ajuste = await self.settlement(symbol)
            if ajuste is not None:
                result.append(ajuste)
        return result
