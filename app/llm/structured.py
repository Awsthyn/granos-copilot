"""Validation of structured (JSON) model output against a Pydantic schema."""

from pydantic import BaseModel, ValidationError

from app.llm.errors import LLMResponseError


def parse_structured[T: BaseModel](text: str, schema: type[T]) -> T:
    """Validate the model's JSON text as `schema`.

    Invalid output raises `LLMResponseError` and is never repaired: callers decide
    what to do (e.g. P3 sends the document to manual review). The error message
    lists the failing fields, not the model's text, so documents do not leak to logs.
    """
    if not text.strip():
        raise LLMResponseError(f"Empty structured output for {schema.__name__}")
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"]) or "<root>" for err in exc.errors()})
        raise LLMResponseError(
            f"Structured output does not match {schema.__name__}: "
            f"{exc.error_count()} error(s) in {fields}"
        ) from exc
