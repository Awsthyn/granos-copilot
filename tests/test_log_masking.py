import logging
from collections.abc import Iterator

import pytest
from uvicorn.logging import AccessFormatter

from app.core.log_masking import (
    CUIT_MASK,
    MAX_MESSAGE_CHARS,
    MaskingRecordFactory,
    install_log_masking,
    mask_text,
)
from app.db.session import create_engine
from app.main import create_app
from tests.conftest import make_settings

CUIT = "30-71234567-9"
DOCUMENT = "CONFIRMACIÓN DE VENTA " + "Soja 500 t a USD 300 entrega en Rosario. " * 200


@pytest.fixture
def masked_logging() -> Iterator[None]:
    previous = logging.getLogRecordFactory()
    logging.setLogRecordFactory(MaskingRecordFactory(previous))
    yield
    logging.setLogRecordFactory(previous)


def test_mask_text_hides_cuit_in_every_common_spelling() -> None:
    """Protects CUIT masking; rejects a log line showing the number, with or without dashes."""
    text = mask_text(f"a {CUIT} b 30712345679 c 30 71234567 9")
    assert "71234567" not in text
    assert text.count(CUIT_MASK) == 3


def test_mask_text_leaves_prices_and_dates_alone() -> None:
    """Protects useful log content; rejects a mask so greedy it eats prices, tonnages or dates."""
    text = "precio 300.50 USD, 1500 t, fecha 2026-12-06, run 12345678"
    assert mask_text(text) == text


def test_log_record_masks_cuit_passed_as_argument(
    masked_logging: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Protects the record factory; rejects a CUIT that reaches the log through %-style args."""
    with caplog.at_level(logging.INFO):
        logging.getLogger("test.masking").info("productor %s sin match", CUIT)
    assert CUIT not in caplog.text
    assert CUIT_MASK in caplog.text


def test_log_record_truncates_full_document_text(
    masked_logging: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Protects against dumping a whole confirmation; rejects a log message longer than the cap."""
    with caplog.at_level(logging.INFO):
        logging.getLogger("test.masking").info("documento: %s", DOCUMENT)
    [record] = caplog.records
    assert len(record.getMessage()) < MAX_MESSAGE_CHARS + 40
    assert "truncated" in record.getMessage()


def test_traceback_text_is_masked(masked_logging: None, caplog: pytest.LogCaptureFixture) -> None:
    """Protects logger.exception; rejects a traceback whose exception message prints a CUIT."""
    with caplog.at_level(logging.ERROR):
        try:
            raise ValueError(f"fila inválida para {CUIT}")
        except ValueError:
            logging.getLogger("test.masking").exception("falló la carga")
    assert CUIT not in caplog.text
    assert "ValueError" in caplog.text


def test_uvicorn_access_log_keeps_its_arguments(masked_logging: None) -> None:
    """Protects uvicorn's access log in the container; rejects records whose args were dropped."""

    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("172.17.0.1:50962", "GET", "/health", "1.1", 200),
        None,
    )

    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s').format(record)

    assert line == '172.17.0.1:50962 - "GET /health HTTP/1.1" 200 OK'


def test_access_log_path_with_cuit_is_masked_and_still_formats(masked_logging: None) -> None:
    """Protects CUITs in request paths; rejects a CUIT in the access log or a broken log line."""

    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("172.17.0.1:50962", "GET", f"/productores/{CUIT}", "1.1", 200),
        None,
    )

    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s').format(record)

    assert CUIT not in line
    assert f"/productores/{CUIT_MASK}" in line


def test_create_app_installs_masking_once() -> None:
    """Protects the wiring in create_app; rejects unmasked logs or a double-wrapped factory."""
    previous = logging.getLogRecordFactory()
    try:
        create_app(make_settings())
        create_app(make_settings())
        factory = logging.getLogRecordFactory()
        assert isinstance(factory, MaskingRecordFactory)
        assert not isinstance(factory.previous, MaskingRecordFactory)
        install_log_masking()
        assert logging.getLogRecordFactory() is factory
    finally:
        logging.setLogRecordFactory(previous)


def test_engine_hides_bound_parameters() -> None:
    """Protects SQL error messages; rejects an engine that echoes bound CUITs or text in errors."""
    engine = create_engine("postgresql+asyncpg://u:p@localhost:5432/db")
    assert engine.sync_engine.hide_parameters is True
