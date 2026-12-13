# observability-lib

Shared OpenTelemetry hooks for the API, manager, and provider libraries. It
exports traces, metrics, and Python logs over OTLP/HTTP. With the Grafana
`grafana/otel-lgtm` container running locally, the default endpoint is
`http://localhost:4318`.

Use [`../observability/compose.yaml`](../observability/compose.yaml) to start the
local Grafana/Tempo/Loki/Prometheus stack with a larger Tempo attribute limit.

## Configure with environment variables

```dotenv
OBSERVABILITY_ENABLED=false
OBSERVABILITY_SERVICE_NAME=indian-share-market-api
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
OBSERVABILITY_TRACES_ENABLED=true
OBSERVABILITY_METRICS_ENABLED=true
OBSERVABILITY_LOGS_ENABLED=true
OBSERVABILITY_CAPTURE_MESSAGES=false
OBSERVABILITY_MAX_MESSAGE_CHARS=1200
OBSERVABILITY_CAPTURE_GENAI_CONTENT=false
OBSERVABILITY_MAX_GENAI_CONTENT_CHARS=20000
```

`OBSERVABILITY_ENABLED` is the master switch. Signal switches are read only
when it is enabled. Message bodies are not recorded by default; opt in with
`OBSERVABILITY_CAPTURE_MESSAGES=true` for local debugging. Captured content is
truncated and common secret patterns are redacted. Do not enable content capture
for shared or production telemetry without reviewing the data policy.

Set `OBSERVABILITY_CAPTURE_GENAI_CONTENT=true` to attach each model request and
response directly to its `gen_ai.chat` span as the `gen_ai.input.messages`,
`gen_ai.request.options`, and `gen_ai.output.messages` attributes. Requests
include the complete message history and tool schemas/options; responses
include assistant text and any tool calls/arguments. Executed tool
results are attached to the enclosing chat span as `app.tool.result` events and
are also included in the next model request. Payloads are redacted and capped at
`OBSERVABILITY_MAX_GENAI_CONTENT_CHARS` characters per attribute/event (default 20,000).
This setting is off by default because prompts, tool results, and model outputs
can contain sensitive data. Restart the API after changing it.

### Allow longer payloads in Tempo

The application capture limit is separate from Tempo's ingestion limit. Tempo
defaults to truncating any single attribute above 2,048 bytes before storing it,
so a long `gen_ai.input.messages` value can be cut off even when its
`gen_ai.input.messages.truncated` attribute is `false`. For the
`grafana/otel-lgtm` container, raise Tempo's distributor limit when starting the
container (or add this environment variable to its Compose service):

```dotenv
TEMPO_EXTRA_ARGS=--distributor.max-attribute-bytes=100000
```

The example allows roughly 100 KB per attribute; keep it at least as large as
the app's `OBSERVABILITY_MAX_GENAI_CONTENT_CHARS` setting, allowing for UTF-8
bytes. Recreate/restart the LGTM container after changing its environment, then
send a new request. Previously stored traces remain truncated. Larger attributes
increase trace storage and memory use, so use this setting for local debugging
and keep it to the size you need. The LGTM image supports `TEMPO_EXTRA_ARGS` and
the Tempo distributor `max_attribute_bytes` setting; see the [LGTM
configuration guide](https://github.com/grafana/docker-otel-lgtm#customize-backend-configuration)
and [Tempo's attribute-size guidance](https://grafana.com/docs/tempo/latest/configuration/#set-max-attribute-size-to-help-control-out-of-memory-crashes).

Optional OTLP settings:

```dotenv
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:4318/v1/traces
OTEL_EXPORTER_OTLP_METRICS_ENDPOINT=http://localhost:4318/v1/metrics
OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=http://localhost:4318/v1/logs
OTEL_EXPORTER_OTLP_HEADERS=
```

Leave the signal-specific endpoint variables empty to derive them from the
common endpoint. Set `OBSERVABILITY_ENABLED=false` to disable exporting. The
instrumentation calls remain safe no-ops in this mode.

## Reusable hooks

```python
from observability_lib import telemetry

telemetry.configure_from_env()

with telemetry.tool_call("get_option_chain", attributes={"market.symbol": "NIFTY50"}):
    ...

with telemetry.api_call("upstox", "option_chain"):
    ...

with telemetry.llm_call(provider="gemini", model="gemma-model") as span:
    response = client.complete(messages)
    telemetry.record_llm_usage(
        span,
        response.usage,
        provider="gemini",
        model="gemma-model",
    )

telemetry.record_message("user", message, direction="input")
```

Use `@telemetry.hook("name", kind="internal")` on synchronous or asynchronous
functions and class methods to add a span. The API initializes FastAPI server
spans at startup. Wrap third-party HTTP calls in `telemetry.api_call`; the
Upstox library does this around its actual `requests` calls. `agentic-lib`
records each model request and any provider-reported token usage; the market
manager traces expiry/chain tools.

## Metrics

The library emits model call counts, input/output token usage when included by
the provider response, tool call counts, external API operation counts, and
operation duration histograms. Token usage is never guessed: spans mark usage
unavailable if the provider response does not include it. HTTP status and
request duration are recorded by the Upstox API hook and FastAPI middleware.
Failed spans also increment `app.operation.error.count` with the operation and
exception type.
