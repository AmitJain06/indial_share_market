"""Environment-configured OpenTelemetry hooks used across project packages."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from functools import wraps
import inspect
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

_SECRET_PATTERN = re.compile(
    r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+|"
    r"((?:access[_ -]?token|api[_ -]?key|password|secret)\s*[:=]\s*)[^\s,;]+"
)
_SECRET_KEYS = re.compile(
    r"(?i)(authorization|access[_ -]?token|api[_ -]?key|password|secret)"
)


def _enabled_from_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _usage_value(usage: Any, *keys: str) -> int | None:
    for key in keys:
        value = usage.get(key) if isinstance(usage, Mapping) else getattr(usage, key, None)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return None


def _redact_secrets(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        prefix = match.group(1) or match.group(2) or ""
        return f"{prefix}[REDACTED]"

    return _SECRET_PATTERN.sub(replace, text)


def _json_safe(value: Any) -> Any:
    """Convert common SDK objects to JSON and redact values under secret keys."""
    if hasattr(value, "model_dump"):
        try:
            value = value.model_dump(mode="json")
        except (TypeError, ValueError):
            value = value.model_dump()
    elif hasattr(value, "dict") and callable(value.dict):
        value = value.dict()

    if isinstance(value, Mapping):
        return {
            str(key): "[REDACTED]" if _SECRET_KEYS.search(str(key)) else _json_safe(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, str):
        return _redact_secrets(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _redact_secrets(str(value))


class Observability:
    """Shared tracing, metrics, and logs with a no-op mode when disabled."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._configured = False
        self._enabled = False
        self._capture_messages = False
        self._max_message_chars = 1200
        self._capture_genai_content = False
        self._max_genai_content_chars = 20000
        self._tracer: Any = None
        self._meter: Any = None
        self._token_usage: Any = None
        self._llm_calls: Any = None
        self._tool_calls: Any = None
        self._api_calls: Any = None
        self._operation_errors: Any = None
        self._durations: Any = None
        self._tracer_provider: Any = None
        self._meter_provider: Any = None
        self._logger_provider: Any = None
        self._fastapi_instrumented: set[int] = set()

    @property
    def enabled(self) -> bool:
        self._ensure_configured()
        return self._enabled

    def configure_from_env(self) -> bool:
        """Set up OTLP exporters once using the current process environment."""
        with self._lock:
            if self._configured:
                return self._enabled

            self._configured = True
            self._enabled = _enabled_from_env("OBSERVABILITY_ENABLED", False)
            if not self._enabled:
                return False

            try:
                from opentelemetry import metrics, trace
                from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
                    OTLPMetricExporter,
                )
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                    OTLPSpanExporter,
                )
                try:
                    from opentelemetry import logs as otel_logs
                    from opentelemetry.exporter.otlp.proto.http.log_exporter import (
                        OTLPLogExporter,
                    )
                    from opentelemetry.sdk.logs import LoggerProvider
                    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
                except ImportError:
                    # Compatibility with OpenTelemetry SDK versions before 1.46.
                    from opentelemetry import _logs as otel_logs
                    from opentelemetry.exporter.otlp.proto.http._log_exporter import (
                        OTLPLogExporter,
                    )
                    from opentelemetry.sdk._logs import LoggerProvider
                    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor

                from opentelemetry.instrumentation.logging import LoggingInstrumentor
                from opentelemetry.sdk.metrics import MeterProvider
                from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
                from opentelemetry.sdk.resources import Resource
                from opentelemetry.sdk.trace import TracerProvider
                from opentelemetry.sdk.trace.export import BatchSpanProcessor
            except ImportError as exc:
                self._configured = False
                self._enabled = False
                raise RuntimeError(
                    "Observability is enabled, but the OpenTelemetry extra is "
                    "not installed. Install observability-lib[otel]."
                ) from exc

            endpoint = os.getenv(
                "OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318"
            ).rstrip("/")
            service_name = os.getenv(
                "OBSERVABILITY_SERVICE_NAME",
                os.getenv("OTEL_SERVICE_NAME", "indian-share-market-api"),
            )
            resource = Resource.create({"service.name": service_name})
            headers = self._exporter_headers()

            if _enabled_from_env("OBSERVABILITY_TRACES_ENABLED", True):
                self._tracer_provider = TracerProvider(resource=resource)
                self._tracer_provider.add_span_processor(
                    BatchSpanProcessor(
                        OTLPSpanExporter(
                            endpoint=self._signal_endpoint("TRACES", endpoint),
                            headers=headers,
                        )
                    )
                )
                trace.set_tracer_provider(self._tracer_provider)
                self._tracer = trace.get_tracer("observability_lib")

            if _enabled_from_env("OBSERVABILITY_METRICS_ENABLED", True):
                metric_reader = PeriodicExportingMetricReader(
                    OTLPMetricExporter(
                        endpoint=self._signal_endpoint("METRICS", endpoint),
                        headers=headers,
                    )
                )
                self._meter_provider = MeterProvider(
                    resource=resource,
                    metric_readers=[metric_reader],
                )
                metrics.set_meter_provider(self._meter_provider)
                self._meter = metrics.get_meter("observability_lib")
                self._token_usage = self._meter.create_histogram(
                    "gen_ai.client.token.usage",
                    unit="{token}",
                    description="Input and output tokens reported by model providers.",
                )
                self._llm_calls = self._meter.create_counter(
                    "gen_ai.client.operation.count",
                    unit="{call}",
                    description="Number of model API calls.",
                )
                self._tool_calls = self._meter.create_counter(
                    "app.tool.call.count",
                    unit="{call}",
                    description="Number of application tool calls.",
                )
                self._api_calls = self._meter.create_counter(
                    "app.external_api.call.count",
                    unit="{call}",
                    description="Number of external API operations.",
                )
                self._operation_errors = self._meter.create_counter(
                    "app.operation.error.count",
                    unit="{error}",
                    description="Number of failed instrumented operations.",
                )
                self._durations = self._meter.create_histogram(
                    "app.operation.duration",
                    unit="s",
                    description="Duration of instrumented application operations.",
                )

            if _enabled_from_env("OBSERVABILITY_LOGS_ENABLED", True):
                self._logger_provider = LoggerProvider(resource=resource)
                self._logger_provider.add_log_record_processor(
                    BatchLogRecordProcessor(
                        OTLPLogExporter(
                            endpoint=self._signal_endpoint("LOGS", endpoint),
                            headers=headers,
                        )
                    )
                )
                otel_logs.set_logger_provider(self._logger_provider)
                LoggingInstrumentor().instrument(
                    set_logging_format=False,
                    log_handler_level=logging.INFO,
                )

            self._capture_messages = _enabled_from_env(
                "OBSERVABILITY_CAPTURE_MESSAGES", False
            )
            self._capture_genai_content = _enabled_from_env(
                "OBSERVABILITY_CAPTURE_GENAI_CONTENT", False
            )
            try:
                self._max_message_chars = max(
                    0, int(os.getenv("OBSERVABILITY_MAX_MESSAGE_CHARS", "1200"))
                )
            except ValueError:
                self._max_message_chars = 1200
            try:
                self._max_genai_content_chars = max(
                    0,
                    int(os.getenv("OBSERVABILITY_MAX_GENAI_CONTENT_CHARS", "20000")),
                )
            except ValueError:
                self._max_genai_content_chars = 20000

            self._register_shutdown()
            return True

    def instrument_fastapi(self, app: Any) -> None:
        """Add FastAPI server spans and HTTP metrics to an application."""
        if not self._ensure_configured() or id(app) in self._fastapi_instrumented:
            return
        app.add_middleware(_FastAPIObservabilityMiddleware, observability=self)
        self._fastapi_instrumented.add(id(app))

    @contextmanager
    def span(
        self,
        name: str,
        *,
        kind: str = "internal",
        attributes: Mapping[str, Any] | None = None,
    ) -> Iterator[Any]:
        """Create a span and record duration/errors when telemetry is enabled."""
        if not self._ensure_configured():
            yield _NoopSpan()
            return

        from opentelemetry.trace import Status, StatusCode

        span_attributes = {"operation.kind": kind}
        if attributes:
            span_attributes.update(attributes)
        started = time.perf_counter()
        self._count_operation(kind, name, span_attributes)
        span_context = (
            self._tracer.start_as_current_span(
                name,
                attributes=span_attributes,
                record_exception=False,
                set_status_on_exception=False,
            )
            if self._tracer is not None
            else nullcontext(_NoopSpan())
        )
        with span_context as current_span:
            try:
                yield current_span
            except Exception as exc:
                current_span.set_attribute("error.type", type(exc).__name__)
                current_span.record_exception(exc)
                current_span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                if self._operation_errors is not None:
                    self._operation_errors.add(
                        1,
                        {
                            "operation.kind": kind,
                            "operation.name": name,
                            "error.type": type(exc).__name__,
                        },
                    )
                raise
            finally:
                if self._durations is not None:
                    self._durations.record(
                        time.perf_counter() - started,
                        {"operation.kind": kind, "operation.name": name},
                    )

    @contextmanager
    def llm_call(self, *, provider: str, model: str) -> Iterator[Any]:
        """Trace a model call; attach reported usage with record_llm_usage."""
        attributes = {"gen_ai.system": provider, "gen_ai.request.model": model}
        with self.span("gen_ai.chat", kind="gen_ai", attributes=attributes) as span:
            yield span

    def record_llm_usage(
        self,
        span: Any,
        usage: Any,
        *,
        provider: str,
        model: str,
    ) -> None:
        """Attach provider-reported input/output token usage to the span/metric."""
        input_tokens = _usage_value(
            usage, "prompt_tokens", "input_tokens", "prompt_eval_count"
        )
        output_tokens = _usage_value(
            usage, "completion_tokens", "output_tokens", "eval_count"
        )
        if input_tokens is not None:
            span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
            if self._token_usage is not None:
                self._token_usage.record(
                    input_tokens,
                    {
                        "gen_ai.token.type": "input",
                        "gen_ai.system": provider,
                        "gen_ai.request.model": model,
                    },
                )
        if output_tokens is not None:
            span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
            if self._token_usage is not None:
                self._token_usage.record(
                    output_tokens,
                    {
                        "gen_ai.token.type": "output",
                        "gen_ai.system": provider,
                        "gen_ai.request.model": model,
                    },
                )
        if input_tokens is None and output_tokens is None:
            span.set_attribute("gen_ai.usage.available", False)
        else:
            span.set_attribute("gen_ai.usage.available", True)

    def record_genai_request(
        self,
        span: Any,
        *,
        model: str,
        messages: Any,
        options: Mapping[str, Any],
    ) -> None:
        """Record the model request, including prior tool results, when opted in."""
        if not self._capture_genai_content or not self._max_genai_content_chars:
            return
        self._record_payload_attributes(
            span,
            {
                "gen_ai.input.messages": messages,
                "gen_ai.request.options": options,
            },
        )

    def record_genai_response(self, span: Any, response: Any) -> None:
        """Record the full model response, including function/tool calls, if enabled."""
        if not self._capture_genai_content or not self._max_genai_content_chars:
            return
        self._record_payload_attributes(
            span, {"gen_ai.output.messages": response}
        )

    def record_tool_result(
        self,
        name: str,
        call_id: str,
        result: Any,
    ) -> None:
        """Attach an executed tool's result to the current chat trace span."""
        if not self._capture_genai_content or not self._max_genai_content_chars:
            return
        if not self._ensure_configured() or self._tracer is None:
            return
        from opentelemetry import trace

        self._record_payload_event(
            trace.get_current_span(),
            "app.tool.result",
            {"tool.name": name, "tool.call_id": call_id, "tool.result": result},
        )

    def _record_payload_event(
        self,
        span: Any,
        event_name: str,
        payload: Mapping[str, Any],
    ) -> None:
        serialized = json.dumps(
            _json_safe(payload), ensure_ascii=False, separators=(",", ":")
        )
        limit = self._max_genai_content_chars
        span.add_event(
            event_name,
            {
                "payload": serialized[:limit],
                "payload.truncated": len(serialized) > limit,
            },
        )

    def _record_payload_attributes(
        self,
        span: Any,
        payload: Mapping[str, Any],
    ) -> None:
        limit = self._max_genai_content_chars
        for key, value in payload.items():
            serialized = json.dumps(
                _json_safe(value), ensure_ascii=False, separators=(",", ":")
            )
            span.set_attribute(key, serialized[:limit])
            span.set_attribute(f"{key}.truncated", len(serialized) > limit)

    @contextmanager
    def tool_call(
        self, name: str, *, attributes: Mapping[str, Any] | None = None
    ) -> Iterator[Any]:
        """Trace one application or LLM-requested tool execution."""
        values = {"tool.name": name}
        if attributes:
            values.update(attributes)
        with self.span(f"tool.{name}", kind="tool", attributes=values) as span:
            yield span

    @contextmanager
    def api_call(
        self,
        provider: str,
        operation: str,
        *,
        attributes: Mapping[str, Any] | None = None,
    ) -> Iterator[Any]:
        """Trace a named external API operation around the actual HTTP call."""
        values = {"server.address": provider, "api.operation": operation}
        if attributes:
            values.update(attributes)
        with self.span(
            f"external_api.{provider}.{operation}",
            kind="external_api",
            attributes=values,
        ) as span:
            yield span

    def record_message(
        self,
        role: str,
        content: str,
        *,
        direction: str,
        attributes: Mapping[str, Any] | None = None,
    ) -> None:
        """Attach message metadata to the active chat span; content is opt-in."""
        if not self._ensure_configured() or self._tracer is None:
            return
        from opentelemetry import trace

        span = trace.get_current_span()
        values: dict[str, Any] = {
            "message.role": role,
            "message.direction": direction,
            "message.length": len(content),
        }
        if attributes:
            values.update(attributes)
        if self._capture_messages and self._max_message_chars:
            safe_content = _redact_secrets(content)
            values["message.content"] = safe_content[: self._max_message_chars]
            values["message.content.truncated"] = (
                len(safe_content) > self._max_message_chars
            )
        span.add_event("chat.message", values)

    def hook(
        self,
        name: str | None = None,
        *,
        kind: str = "internal",
        attributes: Mapping[str, Any] | None = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Decorator for synchronous or asynchronous functions and methods."""
        def decorate(function: Callable[P, R]) -> Callable[P, R]:
            span_name = name or function.__qualname__

            if inspect.iscoroutinefunction(function):
                @wraps(function)
                async def async_wrapped(*args: P.args, **kwargs: P.kwargs) -> Any:
                    with self.span(
                        span_name, kind=kind, attributes=attributes
                    ):
                        return await function(*args, **kwargs)

                return async_wrapped  # type: ignore[return-value]

            @wraps(function)
            def wrapped(*args: P.args, **kwargs: P.kwargs) -> Any:
                with self.span(span_name, kind=kind, attributes=attributes):
                    return function(*args, **kwargs)

            return wrapped  # type: ignore[return-value]

        return decorate

    def _count_operation(
        self, kind: str, name: str, attributes: Mapping[str, Any]
    ) -> None:
        metric_attributes = {"operation.name": name}
        if kind == "gen_ai" and self._llm_calls is not None:
            metric_attributes.update(
                {
                    key: attributes[key]
                    for key in ("gen_ai.system", "gen_ai.request.model")
                    if key in attributes
                }
            )
            self._llm_calls.add(1, metric_attributes)
        elif kind == "tool" and self._tool_calls is not None:
            self._tool_calls.add(1, {"tool.name": attributes.get("tool.name", name)})
        elif kind == "external_api" and self._api_calls is not None:
            self._api_calls.add(
                1,
                {
                    "api.provider": attributes.get("server.address", "unknown"),
                    "api.operation": attributes.get("api.operation", name),
                },
            )

    def _ensure_configured(self) -> bool:
        if not self._configured:
            self.configure_from_env()
        return self._enabled

    @staticmethod
    def _signal_endpoint(signal: str, base_endpoint: str) -> str:
        configured = os.getenv(f"OTEL_EXPORTER_OTLP_{signal}_ENDPOINT")
        if configured:
            return configured.strip()
        return f"{base_endpoint}/v1/{signal.lower()}"

    @staticmethod
    def _exporter_headers() -> dict[str, str]:
        raw_headers = os.getenv("OTEL_EXPORTER_OTLP_HEADERS", "")
        headers: dict[str, str] = {}
        for pair in raw_headers.split(","):
            key, separator, value = pair.partition("=")
            if separator and key.strip():
                headers[key.strip()] = value.strip()
        return headers

    def _register_shutdown(self) -> None:
        import atexit

        for provider in (
            self._tracer_provider,
            self._meter_provider,
            self._logger_provider,
        ):
            if provider is not None:
                atexit.register(provider.shutdown)


class _NoopSpan:
    """Small span substitute that keeps disabled hooks safe and dependency-free."""

    @staticmethod
    def set_attribute(*_: Any, **__: Any) -> None:
        return None

    @staticmethod
    def add_event(*_: Any, **__: Any) -> None:
        return None

    @staticmethod
    def set_status(*_: Any, **__: Any) -> None:
        return None

    @staticmethod
    def record_exception(*_: Any, **__: Any) -> None:
        return None


class _FastAPIObservabilityMiddleware:
    """Small ASGI middleware that traces each HTTP request without extra deps."""

    def __init__(self, app: Any, observability: Observability) -> None:
        self.app = app
        self.observability = observability

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        from opentelemetry.trace import Status, StatusCode

        method = scope.get("method", "HTTP")
        path = scope.get("path", "/")
        attributes = {
            "http.request.method": method,
            "url.path": path,
        }
        with self.observability.span(
            f"{method} {path}",
            kind="server",
            attributes=attributes,
        ) as span:
            async def send_with_status(message: dict[str, Any]) -> None:
                if message.get("type") == "http.response.start":
                    status_code = message.get("status")
                    if status_code is not None:
                        span.set_attribute("http.response.status_code", status_code)
                        if status_code >= 500:
                            span.set_status(Status(StatusCode.ERROR))
                await send(message)

            await self.app(scope, receive, send_with_status)


telemetry = Observability()
