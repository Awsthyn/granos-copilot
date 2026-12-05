"""Number/date formatting (Argentine style) and Telegram MarkdownV2 escaping for the brief."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.services.market_snapshot import PricePoint

# Decimals shown per currency: ARS board prices are whole pesos; A3 futures settle in tenths
# of a dollar (minPriceIncrement 0.1 in the instruments API).
PRICE_DECIMALS = {"ARS": 0, "USD": 1}
PCT_DECIMALS = 2
CURRENCY_SYMBOL = {"ARS": "$", "USD": "US$"}

_MARKDOWN_V2_SPECIAL = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")


def quantize(value: Decimal, decimals: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def format_number(value: Decimal, decimals: int) -> str:
    """575000 -> '575.000'; 356.7 -> '356,7' (dot thousands, comma decimals)."""
    rounded = quantize(abs(value), decimals)
    integer, _, fraction = f"{rounded:.{decimals}f}".partition(".")
    grouped = f"{int(integer):,}".replace(",", ".")
    sign = "-" if value < 0 and rounded != 0 else ""
    return f"{sign}{grouped},{fraction}" if fraction else f"{sign}{grouped}"


def format_price(point: PricePoint) -> str:
    decimals = PRICE_DECIMALS.get(point.moneda, 2)
    symbol = CURRENCY_SYMBOL.get(point.moneda, point.moneda)
    return f"{symbol} {format_number(point.precio, decimals)}/t"


def format_change(point: PricePoint) -> str:
    """'+1,89%' or '-0,93%'; empty when there is no previous price in the series."""
    if point.variacion_pct is None:
        return ""
    pct = quantize(point.variacion_pct, PCT_DECIMALS)
    sign = "+" if pct > 0 else ("-" if pct < 0 else "")
    return f"{sign}{format_number(abs(pct), PCT_DECIMALS)}%"


def format_date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def escape_markdown_v2(text: str) -> str:
    """Escape every character Telegram's MarkdownV2 treats as markup."""
    return _MARKDOWN_V2_SPECIAL.sub(r"\\\1", text)
