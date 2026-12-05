"""LLM provider layer.

The only package allowed to import the Gemini (`google.genai`) and Anthropic
(`anthropic`) SDKs. Everything else depends on `LLMProvider` and the neutral
types re-exported here.
"""

from app.llm.base import (
    EMBEDDING_DIMENSIONS,
    AssistantMessage,
    Embedder,
    EmbedTask,
    LLMProvider,
    LLMResponse,
    Message,
    ToolCall,
    ToolResult,
    ToolResultMessage,
    ToolSpec,
    UserMessage,
)
from app.llm.errors import (
    LLMConfigError,
    LLMError,
    LLMResponseError,
    QuotaExceededError,
    TransientLLMError,
)
from app.llm.factory import build_embedder, build_llm_provider
from app.llm.telemetry import (
    InMemoryCallLogger,
    LLMCallLogger,
    LLMCallRecord,
    LLMOperation,
    NullCallLogger,
)

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "AssistantMessage",
    "EmbedTask",
    "Embedder",
    "InMemoryCallLogger",
    "LLMCallLogger",
    "LLMCallRecord",
    "LLMConfigError",
    "LLMError",
    "LLMOperation",
    "LLMProvider",
    "LLMResponse",
    "LLMResponseError",
    "Message",
    "NullCallLogger",
    "QuotaExceededError",
    "ToolCall",
    "ToolResult",
    "ToolResultMessage",
    "ToolSpec",
    "TransientLLMError",
    "UserMessage",
    "build_embedder",
    "build_llm_provider",
]
