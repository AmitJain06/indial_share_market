"""FastAPI application entry point."""

import os
import logging
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from observability_lib import telemetry

from agentic_lib import DEFAULT_GEMINI_MODEL, GEMINI_BASE_URL
from indian_share_market_manager import MarketDataError, generate_chat_response

logger = logging.getLogger(__name__)
telemetry.configure_from_env()

app = FastAPI(
    title="Indian Share Market API",
    version="0.1.0",
    description="HTTP API for the Indian share market business logic.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200", "http://127.0.0.1:4200"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
telemetry.instrument_fastapi(app)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=100)


class ChatResponse(BaseModel):
    message: str


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "indian-share-market-api", "status": "running"}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/chat", response_model=ChatResponse)
@telemetry.hook("chat.process", kind="chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Send all chat messages to the configured LLM and return its reply."""
    api_token = os.getenv("AGENTIC_API_TOKEN", "").strip()
    if not api_token:
        raise HTTPException(
            status_code=503,
            detail="Set AGENTIC_API_TOKEN in the API project's .env file.",
        )

    configured_base_url = os.getenv("AGENTIC_BASE_URL")
    base_url = (
        GEMINI_BASE_URL
        if configured_base_url is None
        else configured_base_url.strip() or None
    )
    model = os.getenv("AGENTIC_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    for message in request.messages:
        telemetry.record_message(
            message.role,
            message.content,
            direction="input",
        )

    try:
        reply = generate_chat_response(
            [message.model_dump() for message in request.messages],
            api_token=api_token,
            model=model,
            base_url=base_url,
            upstox_access_token=os.getenv("UPSTOX_ACCESS_TOKEN"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except MarketDataError as exc:
        logger.exception("Market-data workflow failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        upstream_response = getattr(exc, "response", None)
        if upstream_response is not None:
            try:
                response_body = upstream_response.text[:4000]
            except Exception:
                response_body = "<response body unavailable>"
            logger.error(
                "LLM provider returned HTTP %s: %s",
                getattr(upstream_response, "status_code", "unknown"),
                response_body,
            )
        logger.exception("LLM chat completion failed")
        raise HTTPException(
            status_code=502,
            detail="The language model provider could not complete the request. See the FastAPI terminal for the upstream error.",
        ) from exc

    telemetry.record_message("assistant", reply, direction="output")
    return ChatResponse(message=reply)
