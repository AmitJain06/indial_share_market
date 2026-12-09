from .client import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_BASE_URL,
    AgenticClient,
    AgenticConfigurationError,
    generate_text,
)

def hello() -> str:
    return "Hello from agentic-lib!"


__all__ = [
    "DEFAULT_GEMINI_MODEL",
    "GEMINI_BASE_URL",
    "AgenticClient",
    "AgenticConfigurationError",
    "generate_text",
    "hello",
]
