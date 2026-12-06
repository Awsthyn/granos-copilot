"""Keep CUITs and long document text out of the logs.

Installed once by `create_app`: every log record (ours, uvicorn's, SQLAlchemy's) passes
through `MaskingRecordFactory`, which formats the message, masks CUIT-shaped numbers and
cuts what is left to `MAX_MESSAGE_CHARS`. Tracebacks get the same treatment with a larger
budget. A record therefore never carries a full confirmation or mail, whatever the caller
passed in. SQLAlchemy is also built with `hide_parameters=True` (see app/db/session.py), so
bound values never reach an exception message in the first place.
"""

import logging
import re
import traceback
from typing import Any

# 11 digits with or without the usual dashes: 20-12345678-3, 20123456783, 20 12345678 3.
_CUIT = re.compile(r"(?<!\d)(\d{2})[-\s.]?(\d{8})[-\s.]?(\d)(?!\d)")
CUIT_MASK = "[CUIT]"
MAX_MESSAGE_CHARS = 500
MAX_TRACEBACK_CHARS = 4000
_CUT_MARK = "… [truncated {n} chars]"
_CUT_MARK_HEAD = "[truncated {n} chars] …"


def mask_cuit(text: str) -> str:
    return _CUIT.sub(CUIT_MASK, text)


def mask_text(text: str, limit: int = MAX_MESSAGE_CHARS, *, keep_tail: bool = False) -> str:
    """Mask CUITs, then cut to `limit` characters (with a marker saying how much was cut).

    `keep_tail` keeps the end instead of the start: the useful part of a traceback is its
    last lines (the exception actually raised).
    """
    masked = mask_cuit(text)
    if len(masked) <= limit:
        return masked
    cut = len(masked) - limit
    if keep_tail:
        return _CUT_MARK_HEAD.format(n=cut) + masked[-limit:]
    return masked[:limit] + _CUT_MARK.format(n=cut)


class MaskingRecordFactory:
    """A `logging` record factory that wraps the previous one and masks what it built."""

    def __init__(self, previous: Any) -> None:
        self.previous = previous

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record: logging.LogRecord = self.previous(*args, **kwargs)
        try:
            message = record.getMessage()
        except Exception:  # a bad format string must not break logging
            message = str(record.msg)
        record.msg = mask_text(message)
        record.args = None
        if record.exc_info and record.exc_info[1] is not None:
            # Formatters reuse a pre-set exc_text instead of formatting exc_info again.
            formatted = "".join(traceback.format_exception(*record.exc_info)).rstrip("\n")
            record.exc_text = mask_text(formatted, MAX_TRACEBACK_CHARS, keep_tail=True)
        if record.stack_info:
            record.stack_info = mask_text(record.stack_info, MAX_TRACEBACK_CHARS, keep_tail=True)
        return record


def install_log_masking() -> None:
    """Install the masking factory process-wide. Calling it again is a no-op."""
    current = logging.getLogRecordFactory()
    if isinstance(current, MaskingRecordFactory):
        return
    logging.setLogRecordFactory(MaskingRecordFactory(current))
