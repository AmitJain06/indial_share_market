"""Example wrapper showing how to use the local agentic-lib package."""

from agentic_lib import generate_text


def ask_agent(prompt: str, api_token: str) -> str:
    """Return a generated string using the configured default Gemini model."""
    return generate_text(prompt, api_token)
