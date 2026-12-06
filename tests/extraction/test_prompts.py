from datetime import date

from app.extraction.prompts import SYSTEM_PROMPT, new_delimiter, user_message


def test_user_message_carries_the_reception_date_outside_the_document() -> None:
    """Protects year inference; rejects a prompt where the model must guess the year alone."""
    delimiter = new_delimiter()
    message = user_message("cerramos el 3/12", delimiter, date(2026, 12, 5))

    assert message.startswith("Fecha de recepción del documento: 2026-12-05.")
    assert message.index("2026-12-05") < message.index(f"<<<{delimiter}>>>")


def test_system_prompt_lists_every_catalog_code() -> None:
    """Protects the catalog in the prompt; rejects a prompt missing a code the validator expects."""
    for code in ("venta_disponible", "venta_forward", "a_fijar", "ARS", "USD"):
        assert f'"{code}"' in SYSTEM_PROMPT
