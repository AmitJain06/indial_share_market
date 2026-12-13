"""Small synchronous client for OpenAI-compatible chat-completion APIs."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from openai import OpenAI
from openai.types.chat import ChatCompletion
from observability_lib import telemetry

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemma-4-31b-it"


class AgenticConfigurationError(ValueError):
    """Raised when required provider configuration is missing."""


class AgenticClient:
    """Synchronous client for Gemini or another OpenAI-compatible provider."""

    def __init__(
        self,
        api_token: str,
        *,
        model: str = DEFAULT_GEMINI_MODEL,
        base_url: str | None = GEMINI_BASE_URL,
        client: OpenAI | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        if not api_token or not api_token.strip():
            raise AgenticConfigurationError("api_token must not be empty")
        if not model or not model.strip():
            raise AgenticConfigurationError("model must not be empty")

        self.model = model.strip()
        self.provider = _provider_name(base_url)
        options: dict[str, Any] = {"api_key": api_token.strip()}
        if base_url is not None:
            options["base_url"] = base_url
        if timeout is not None:
            options["timeout"] = timeout
        if max_retries is not None:
            options["max_retries"] = max_retries
        self._client = client if client is not None else OpenAI(**options)

    def complete(self, messages: Any, **options: Any) -> ChatCompletion:
        """Return the full chat-completion response."""
        with telemetry.llm_call(
            provider=self.provider,
            model=self.model,
        ) as span:
            telemetry.record_genai_request(
                span,
                model=self.model,
                messages=messages,
                options=options,
            )
            completion = self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                **options,
            )
            telemetry.record_genai_response(
                span, getattr(completion, "choices", completion)
            )
            telemetry.record_llm_usage(
                span,
                getattr(completion, "usage", None),
                provider=self.provider,
                model=self.model,
            )
            return completion

    def ask(
        self,
        prompt: str,
        *,
        instructions: str | None = None,
        **options: Any,
    ) -> str:
        """Send a prompt and return the assistant's text response."""
        messages: list[dict[str, str]] = []
        if instructions:
            messages.append({"role": "system", "content": instructions})
        messages.append({"role": "user", "content": prompt})
        completion = self.complete(messages, **options)
        return completion.choices[0].message.content or ""

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> AgenticClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def generate_text(
    prompt: str,
    api_token: str,
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    base_url: str | None = GEMINI_BASE_URL,
    instructions: str | None = None,
    **options: Any,
) -> str:
    """Generate and return a text response using an explicit API token.

    Gemini is the default provider. For OpenAI, pass ``base_url=None`` and
    the desired ``model``. Other OpenAI-compatible providers can be selected
    by passing their API ``base_url`` and model.
    """
    with AgenticClient(api_token, model=model, base_url=base_url) as client:
        return client.ask(prompt, instructions=instructions, **options)


def _provider_name(base_url: str | None) -> str:
    if base_url is None:
        return "openai"
    parsed = urlparse(base_url)
    host = (parsed.hostname or "openai-compatible").lower()
    if "googleapis.com" in host or "generativelanguage" in host:
        return "gemini"
    if "ollama" in host or (host in {"localhost", "127.0.0.1"} and parsed.port == 11434):
        return "ollama"
    return host
