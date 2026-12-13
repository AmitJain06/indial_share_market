# Local observability stack

This folder runs Grafana, Tempo, Loki, and Prometheus using Grafana's
`grafana/otel-lgtm` development image. `tempo-config.yaml` is based on the
image's default Tempo configuration and raises the distributor attribute limit
to 100,000 bytes so long GenAI request/response attributes are not cut at
Tempo's default 2 KB. The named `lgtm-data` volume keeps backend data when the
container is recreated.

## Start Grafana and the telemetry backends

If another container is already publishing ports `3000`, `4317`, or `4318`, stop
it first. From this folder run:

```powershell
docker compose up -d
```

Open Grafana at `http://localhost:3000` and sign in with the development image's
default credentials (`admin` / `admin`). The API exports OTLP/HTTP data to
`http://localhost:4318`; OTLP/gRPC is available on `4317`.

In `indian_share_market_api/.env`, enable observability:

```dotenv
OBSERVABILITY_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
OBSERVABILITY_CAPTURE_GENAI_CONTENT=true
OBSERVABILITY_MAX_GENAI_CONTENT_CHARS=20000
```

Restart the API and send a new chat request. In Grafana, use **Explore → Tempo**
to open its trace and inspect the `gen_ai.chat` span attributes. Increase
`OBSERVABILITY_MAX_GENAI_CONTENT_CHARS` and `distributor.max_attribute_bytes` in
`tempo-config.yaml` together if you need to capture larger requests.

Stop the stack with `docker compose down`. This preserves the named volume.
Avoid `docker compose down -v` if you want to keep stored telemetry.
