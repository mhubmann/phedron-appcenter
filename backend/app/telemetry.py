import json
import logging
import re
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlparse
import httpx
from fastapi import FastAPI
from .config import Settings

try:
    from opentelemetry import propagate, trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.grpc import GrpcAioInstrumentorClient
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.logging import LoggingInstrumentor
    from opentelemetry.propagators.composite import CompositePropagator
    from opentelemetry.baggage.propagation import W3CBaggagePropagator
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False

logger = logging.getLogger("phedron.telemetry")

_HEX_32_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_HEX_16_RE = re.compile(r"^[0-9a-fA-F]{16}$")
_SENSITIVE_ATTR_RE = re.compile(
    r"(authorization|cookie|token|secret|password|passwd|api[-_]?key|credential|email|phone|address|ssn|jwt|bearer|session[-_]?id)",
    re.IGNORECASE,
)
_ALLOWED_BROWSER_SERVICE_NAME = "phedron-frontend"
_MAX_ATTRS_PER_SPAN = 32
_MAX_ATTR_VALUE_LEN = 256
_MAX_SPAN_NAME_LEN = 160
_MAX_EVENT_COUNT = 16
_RATE_LIMIT_WINDOW_SECONDS = 60.0
_RATE_LIMIT_MAX_REQUESTS = 30

_provider: Any = None
_forward_client: httpx.AsyncClient | None = None
_initialized = False


class TraceCorrelatedJsonFormatter(logging.Formatter):
    """Formats backend logs as single-line JSON with OpenTelemetry trace/span correlation."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        trace_id = get_current_trace_id()
        span_id = get_current_span_id()
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "service": self._service_name,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if trace_id:
            payload["trace_id"] = trace_id
        if span_id:
            payload["span_id"] = span_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_structured_logging(service_name: str) -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(TraceCorrelatedJsonFormatter(service_name))
        root.addHandler(handler)
    else:
        formatter = TraceCorrelatedJsonFormatter(service_name)
        for handler in root.handlers:
            handler.setFormatter(formatter)


def get_current_trace_id() -> str:
    if not OTEL_AVAILABLE:
        return ""
    span = trace.get_current_span()
    if span is None:
        return ""
    ctx = span.get_span_context()
    if ctx is None or not ctx.is_valid:
        return ""
    return f"{ctx.trace_id:032x}"


def get_current_span_id() -> str:
    if not OTEL_AVAILABLE:
        return ""
    span = trace.get_current_span()
    if span is None:
        return ""
    ctx = span.get_span_context()
    if ctx is None or not ctx.is_valid:
        return ""
    return f"{ctx.span_id:016x}"


def get_current_traceparent() -> str:
    if not OTEL_AVAILABLE:
        return ""
    span = trace.get_current_span()
    if span is None:
        return ""
    ctx = span.get_span_context()
    if ctx is None or not ctx.is_valid:
        return ""
    flags = f"{int(ctx.trace_flags):02x}"
    return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{flags}"


def get_tracer(name: str = "phedron.backend"):
    if not OTEL_AVAILABLE:
        return None
    return trace.get_tracer(name)


def init_telemetry(settings: Settings, app: FastAPI | None = None) -> bool:
    """
    Initialize OpenTelemetry tracing with W3C TraceContext/Baggage propagation across:
      Browser/PWA -> FastAPI -> HTTPX (OMS & Keycloak) / gRPC (db-grpc) -> asyncpg (PostgreSQL)
    """
    global _provider, _initialized
    if settings.OTEL_LOG_CORRELATION:
        configure_structured_logging(settings.OTEL_SERVICE_NAME)

    if not settings.is_otel_active:
        return False
    if not OTEL_AVAILABLE:
        logger.warning("OTEL is enabled but OpenTelemetry packages are not installed.")
        return False

    if not _initialized:
        resource = Resource.create(
            {
                "service.name": settings.OTEL_SERVICE_NAME,
                "service.version": "1.0.0",
                "deployment.environment": settings.APP_ENV,
            }
        )
        sampler = ParentBased(TraceIdRatioBased(settings.OTEL_SAMPLE_RATE))
        provider = TracerProvider(resource=resource, sampler=sampler)

        endpoint = settings.otel_traces_endpoint
        if endpoint:
            exporter = OTLPSpanExporter(
                endpoint=endpoint,
                headers=settings.otel_exporter_headers or None,
                timeout=10,
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))

        trace.set_tracer_provider(provider)
        propagate.set_global_textmap(
            CompositePropagator([TraceContextTextMapPropagator(), W3CBaggagePropagator()])
        )

        # Instrument outbound HTTPX (OMS gateway & Keycloak) and gRPC async client (db-grpc)
        HTTPXClientInstrumentor().instrument()
        GrpcAioInstrumentorClient().instrument()
        if settings.OTEL_LOG_CORRELATION:
            LoggingInstrumentor().instrument(set_logging_format=False)

        _provider = provider
        _initialized = True
        logger.info(
            "OpenTelemetry initialized (service=%s, endpoint_configured=%s, sample_rate=%.2f)",
            settings.OTEL_SERVICE_NAME,
            bool(endpoint),
            settings.OTEL_SAMPLE_RATE,
        )

    if app is not None and not getattr(app.state, "_otel_instrumented", False):
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls=r"^(/health|/api/telemetry/v1/traces)$",
        )
        app.state._otel_instrumented = True

    return True


def shutdown_telemetry() -> None:
    global _provider
    if _provider is not None:
        try:
            _provider.shutdown()
        except Exception:
            pass
        _provider = None


async def close_telemetry_forwarder() -> None:
    global _forward_client
    if _forward_client is not None:
        await _forward_client.aclose()
        _forward_client = None


class SlidingWindowRateLimiter:
    """Bounded in-memory per-subject rate limiter protecting telemetry ingestion."""

    def __init__(self, max_requests: int = _RATE_LIMIT_MAX_REQUESTS, window_seconds: float = _RATE_LIMIT_WINDOW_SECONDS) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        if len(self._buckets) > 2000:
            self._buckets.clear()
        bucket = self._buckets[key]
        cutoff = now - self._window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self._max_requests:
            return False
        bucket.append(now)
        return True


telemetry_rate_limiter = SlidingWindowRateLimiter()


def _sanitize_otlp_any_value(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if "stringValue" in raw:
        val = str(raw["stringValue"])[:_MAX_ATTR_VALUE_LEN]
        return {"stringValue": val}
    if "boolValue" in raw and isinstance(raw["boolValue"], bool):
        return {"boolValue": raw["boolValue"]}
    if "intValue" in raw:
        try:
            return {"intValue": str(int(raw["intValue"]))}
        except (TypeError, ValueError):
            return None
    if "doubleValue" in raw:
        try:
            return {"doubleValue": float(raw["doubleValue"])}
        except (TypeError, ValueError):
            return None
    return None


def _sanitize_attributes(raw_attrs: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_attrs, list):
        return []
    sanitized: list[dict[str, Any]] = []
    for entry in raw_attrs:
        if len(sanitized) >= _MAX_ATTRS_PER_SPAN:
            break
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        if not isinstance(key, str):
            continue
        clean_key = key.strip()[:64]
        if not clean_key or _SENSITIVE_ATTR_RE.search(clean_key):
            continue
        clean_val = _sanitize_otlp_any_value(entry.get("value"))
        if clean_val is None:
            continue
        sanitized.append({"key": clean_key, "value": clean_val})
    return sanitized


def _validate_nano_timestamp(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text.isdigit() or len(text) > 22:
        raise ValueError("Invalid OTLP nanosecond timestamp")
    return text


def sanitize_otlp_trace_payload(
    payload: Any,
    *,
    app_env: str,
    max_spans: int,
) -> tuple[dict[str, Any], int]:
    """
    Validate and scrub an incoming browser OTLP/HTTP JSON trace payload before
    forwarding to the internal OpenTelemetry Collector:
    - Enforces valid W3C hex traceId/spanId/parentSpanId
    - Caps span count, attribute count, name length, and value length
    - Scrubs credentials, PII, and session-related attribute keys
    - Pins service.name='phedron-frontend' and deployment.environment=APP_ENV
    """
    if not isinstance(payload, dict):
        raise ValueError("OTLP payload must be a JSON object.")

    raw_resource_spans = payload.get("resourceSpans")
    if not isinstance(raw_resource_spans, list):
        raise ValueError("OTLP payload must contain a 'resourceSpans' array.")

    total_spans = 0
    clean_resource_spans: list[dict[str, Any]] = []

    for rs in raw_resource_spans:
        if not isinstance(rs, dict):
            continue
        raw_scope_spans = rs.get("scopeSpans")
        if not isinstance(raw_scope_spans, list):
            continue

        clean_scope_spans: list[dict[str, Any]] = []
        for ss in raw_scope_spans:
            if not isinstance(ss, dict):
                continue
            raw_spans = ss.get("spans")
            if not isinstance(raw_spans, list):
                continue

            clean_spans: list[dict[str, Any]] = []
            for sp in raw_spans:
                if not isinstance(sp, dict):
                    raise ValueError("Each OTLP span entry must be a JSON object.")
                total_spans += 1
                if total_spans > max_spans:
                    raise ValueError(f"Span batch exceeds maximum allowed count ({max_spans}).")

                trace_id = str(sp.get("traceId") or "").strip().lower()
                span_id = str(sp.get("spanId") or "").strip().lower()
                if not _HEX_32_RE.match(trace_id) or trace_id == "0" * 32:
                    raise ValueError("Invalid OTLP span traceId.")
                if not _HEX_16_RE.match(span_id) or span_id == "0" * 16:
                    raise ValueError("Invalid OTLP span spanId.")

                parent_span_id = str(sp.get("parentSpanId") or "").strip().lower()
                if parent_span_id and not _HEX_16_RE.match(parent_span_id):
                    raise ValueError("Invalid OTLP span parentSpanId.")

                name = str(sp.get("name") or "").strip()[:_MAX_SPAN_NAME_LEN]
                if not name:
                    raise ValueError("OTLP span name must be non-empty.")

                kind = sp.get("kind", 1)
                if not isinstance(kind, int) or kind < 0 or kind > 5:
                    kind = 1

                start_ns = _validate_nano_timestamp(sp.get("startTimeUnixNano"))
                end_ns = _validate_nano_timestamp(sp.get("endTimeUnixNano"))

                clean_span: dict[str, Any] = {
                    "traceId": trace_id,
                    "spanId": span_id,
                    "name": name,
                    "kind": kind,
                    "startTimeUnixNano": start_ns,
                    "endTimeUnixNano": end_ns,
                    "attributes": _sanitize_attributes(sp.get("attributes")),
                }
                if parent_span_id and parent_span_id != "0" * 16:
                    clean_span["parentSpanId"] = parent_span_id

                raw_status = sp.get("status")
                if isinstance(raw_status, dict):
                    code = raw_status.get("code", 0)
                    if not isinstance(code, int) or code not in (0, 1, 2):
                        code = 0
                    status_obj: dict[str, Any] = {"code": code}
                    msg = raw_status.get("message")
                    if isinstance(msg, str) and msg.strip():
                        status_obj["message"] = msg.strip()[:_MAX_ATTR_VALUE_LEN]
                    clean_span["status"] = status_obj

                raw_events = sp.get("events")
                if isinstance(raw_events, list) and raw_events:
                    clean_events: list[dict[str, Any]] = []
                    for ev in raw_events[:_MAX_EVENT_COUNT]:
                        if not isinstance(ev, dict):
                            continue
                        ev_name = str(ev.get("name") or "").strip()[:64]
                        if not ev_name:
                            continue
                        ev_ts = _validate_nano_timestamp(ev.get("timeUnixNano") or start_ns)
                        clean_events.append(
                            {
                                "name": ev_name,
                                "timeUnixNano": ev_ts,
                                "attributes": _sanitize_attributes(ev.get("attributes")),
                            }
                        )
                    if clean_events:
                        clean_span["events"] = clean_events

                clean_spans.append(clean_span)

            if clean_spans:
                raw_scope = ss.get("scope") if isinstance(ss.get("scope"), dict) else {}
                clean_scope_spans.append(
                    {
                        "scope": {
                            "name": str(raw_scope.get("name") or "phedron.web")[:64],
                            "version": str(raw_scope.get("version") or "1.0.0")[:32],
                        },
                        "spans": clean_spans,
                    }
                )

        if clean_scope_spans:
            clean_resource_spans.append(
                {
                    "resource": {
                        "attributes": [
                            {
                                "key": "service.name",
                                "value": {"stringValue": _ALLOWED_BROWSER_SERVICE_NAME},
                            },
                            {
                                "key": "deployment.environment",
                                "value": {"stringValue": app_env},
                            },
                        ]
                    },
                    "scopeSpans": clean_scope_spans,
                }
            )

    if total_spans == 0:
        raise ValueError("OTLP payload contained no valid spans.")

    return {"resourceSpans": clean_resource_spans}, total_spans


async def forward_otlp_traces(settings: Settings, sanitized_payload: dict[str, Any]) -> bool:
    """
    Forward sanitized browser traces to the server-configured internal OTLP collector.
    Destination URL comes exclusively from server config (never user input).
    """
    global _forward_client
    endpoint = settings.otel_traces_endpoint
    if not endpoint:
        return False
    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "https"):
        logger.warning("Refusing to forward OTLP traces to unsupported URL scheme: %s", parsed.scheme)
        return False

    if _forward_client is None:
        from .tls import RuntimeTLSManager

        tls_ctx = RuntimeTLSManager.get_instance(settings).get_outbound_ssl_context()
        _forward_client = httpx.AsyncClient(timeout=5.0, verify=tls_ctx)

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    headers.update(settings.otel_exporter_headers)

    response = await _forward_client.post(endpoint, json=sanitized_payload, headers=headers)
    if response.status_code >= 400:
        logger.warning("Collector rejected forwarded browser trace batch: HTTP %d", response.status_code)
        return False
    return True
