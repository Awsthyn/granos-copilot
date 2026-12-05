"""Manual smoke test against the real configured LLM provider. Spends quota; never runs in CI.

    uv run python -m app.scripts.llm_smoke

Makes one chat call, one structured call and one embedding. Prints only the
provider, the model, whether each call worked (or the error class) and the vector
length: never prompts, answers or keys.
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.llm import (
    EMBEDDING_DIMENSIONS,
    EmbedTask,
    LLMConfigError,
    LLMProvider,
    UserMessage,
    build_llm_provider,
)

_CHAT_PROMPT = "Respondé solo con la palabra OK."
_STRUCTURED_PROMPT = (
    "Dato ficticio de prueba: una confirmación por 30 toneladas de soja. "
    "Devolvé el grano y las toneladas."
)
_EMBED_TEXT = "Merma por humedad en soja (texto de prueba)."


class SmokeExtraction(BaseModel):
    grain: str = Field(description="Grain name, lowercase, in Spanish")
    tons: float = Field(description="Quantity in metric tons")


@dataclass(frozen=True, slots=True)
class SmokeResult:
    check: str
    model: str
    ok: bool
    detail: str  # error class on failure, vector length for embeddings, else empty


async def _check(name: str, model: str, call: Callable[[], Awaitable[str]]) -> SmokeResult:
    try:
        detail = await call()
    except Exception as exc:
        return SmokeResult(name, model, ok=False, detail=type(exc).__name__)
    return SmokeResult(name, model, ok=True, detail=detail)


async def run_smoke(provider: LLMProvider) -> list[SmokeResult]:
    """Run the three checks; failures are captured, not raised, so every check runs."""

    async def chat() -> str:
        await provider.generate([UserMessage(_CHAT_PROMPT)])
        return ""

    async def structured() -> str:
        await provider.generate_structured([UserMessage(_STRUCTURED_PROMPT)], None, SmokeExtraction)
        return ""

    async def embed() -> str:
        [vector] = await provider.embed([_EMBED_TEXT], EmbedTask.QUERY)
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"expected {EMBEDDING_DIMENSIONS} dims, got {len(vector)}")
        return f"dims={len(vector)}"

    return [
        await _check("chat", provider.chat_model, chat),
        await _check("structured", provider.chat_model, structured),
        await _check("embed", provider.embed_model, embed),
    ]


def format_results(provider_name: str, results: list[SmokeResult]) -> str:
    lines = [f"provider: {provider_name}"]
    for result in results:
        status = "OK" if result.ok else "FAIL"
        detail = f" ({result.detail})" if result.detail else ""
        lines.append(f"{result.check:<11} {result.model:<32} {status}{detail}")
    return "\n".join(lines)


def main() -> int:
    try:
        provider = build_llm_provider(get_settings())
    except LLMConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    results = asyncio.run(run_smoke(provider))
    print(format_results(provider.name, results))
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
