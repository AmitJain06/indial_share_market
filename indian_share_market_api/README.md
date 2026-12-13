# Indian Share Market API

FastAPI service for exposing the repository's business logic over HTTP. The
chat endpoint sends the full conversation history to `indian_share_market_manager`,
which calls the configured LLM provider.

## Configure the environment

Put local API credentials in this project's ignored `.env` file. For Upstox, add your token like this:

```dotenv
UPSTOX_ACCESS_TOKEN=your_upstox_access_token
AGENTIC_API_TOKEN=your_llm_provider_token
```

Add the observability settings from `.env.example` to this project's `.env`
(or copy the example only when creating a new `.env`). Set
`OBSERVABILITY_ENABLED=true` to export traces, metrics, and logs to the local
Grafana OTel endpoint (`http://localhost:4318`). Set it back to `false` to
disable exporting. Message bodies are excluded by default; enable
`OBSERVABILITY_CAPTURE_MESSAGES=true` only when you need local message-level
debugging. To inspect each model call's full request and response directly in
the `gen_ai.chat` span attributes, including tool-call arguments, set
`OBSERVABILITY_CAPTURE_GENAI_CONTENT=true`; payloads are redacted and capped at
20,000 characters per attribute/event by default. Keep this disabled outside local
debugging because prompts and tool results can contain sensitive data. Executed
tool results also appear as `app.tool.result` events on `chat.process` and in
the following `gen_ai.chat` span's message history. The API
instruments FastAPI requests, `agentic-lib` traces model
calls and reported token usage, and the manager traces option-expiry/chain tool
and Upstox API operations. `upstox-lib` adds a provider HTTP span with status
and route attributes; other outbound API calls can use `telemetry.api_call`.
Tempo also has its own per-attribute ingestion limit; see
`../observability-lib/README.md` if Grafana truncates payloads around 2 KB.

`AGENTIC_API_TOKEN` is required for chat. Gemini is the default provider. You
can optionally set `AGENTIC_MODEL` and `AGENTIC_BASE_URL` in `.env` to select a
different OpenAI-compatible model and endpoint. For OpenAI, set
`AGENTIC_MODEL` to the model you want and leave `AGENTIC_BASE_URL` empty.

To use Ollama, set `AGENTIC_BASE_URL` to its OpenAI-compatible endpoint and
`AGENTIC_MODEL` to the exact tag returned by `ollama list`. For example, if
Ollama lists `qwen2.5:3b`:

```dotenv
AGENTIC_API_TOKEN=ollama
AGENTIC_BASE_URL=http://127.0.0.1:11434/v1
AGENTIC_MODEL=qwen2.5:3b
```

The API uses Ollama's prompt-driven tool calling because its OpenAI-compatible
endpoint does not support `tool_choice`. Use a model with tool-calling support;
the market-data flow retries once with a direct tool-call instruction. If the
model still skips the chain call, the API resolves the requested expiry from
the conversation, validates it against Upstox's schedule, fetches the chain,
and asks the model to explain only the returned data.

For max-pain questions, configure `UPSTOX_ACCESS_TOKEN`; the chat manager fetches
the option chain and calculates the strike with the lowest aggregate intrinsic
value from call and put open interest. It defaults to NIFTY 50 and the current
week when the symbol or expiry is omitted.

Do not commit `.env` or put credentials in source files. The browser sends chat
messages to this server; the server adds the token when it calls the provider.

## Run locally

From this directory, sync dependencies and start the development server with the environment loaded. The API declares `observability-lib[otel]` as a local path dependency, so `uv sync` installs that library and its OpenTelemetry dependencies into this API project's `.venv`; do not install it separately. Re-run `uv sync` after changing project dependencies or lockfiles. Use Uvicorn's reload command so edits in sibling projects are picked up too.

If your prompt shows another environment, such as `(agentic-lib)`, run
`deactivate` first. This clears the `VIRTUAL_ENV` mismatch warning; `uv` will
then use the API project's `.venv`.

```powershell
uv sync
uv run --env-file .env uvicorn indian_share_market_api.main:app --reload --reload-dir src --reload-dir ../indian_share_market_manager/src --reload-dir ../agentic-lib/src --reload-dir ../observability-lib/src --reload-dir ../upstox-lib/src
```

The API runs at `http://127.0.0.1:8000`. Interactive API documentation is at
`http://127.0.0.1:8000/docs`; the health endpoint is `/health`. The chat route
is `POST /api/chat` with a JSON body containing a `messages` array of
`{ "role": "user" | "assistant", "content": "..." }` objects.

To start the production server locally, use:

```powershell
uv run --env-file .env fastapi run
```
