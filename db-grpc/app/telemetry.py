import json
import logging
from typing import Any
from .config import Settings

try:
    from opentelemetry import propagate, trace
    from opentelemetry.baggage.propagation import W3CBaggagePropagator
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
    from opentelemetry.instrumentation.grpc import GrpcAioInstrumentorServer
    from opentelemetry.instrumentation.logging import LoggingInstrumentor
    from opentelemetry.propagators.composite import CompositePropagator
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import Decision, ParentBased, Sampler, SamplingResult, TraceIdRatioBased
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False

logger = logging.getLogger("phedron.db_grpc.telemetry")

_IGNORED_GRPC_METHODS = (
    "/grpc.health.v1.Health/Check",
    "/grpc.health.v1.Health/Watch",
)

_provider: Any = None
_initialized = False


class TraceCorrelatedJsonFormatter(logging.Formatter):
    """Formats db-grpc logs as single-line JSON with OpenTelemetry trace/span correlation."""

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
    formatter = TraceCorrelatedJsonFormatter(service_name)
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        root.addHandler(handler)
    else:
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


def is_ignored_grpc_span(name: str, attributes: dict[str, Any] | None = None) -> bool:
    """Drop repetitive gRPC healthcheck probes so traces stay signal-rich."""
    normalized = (name or "").strip()
    if normalized in _IGNORED_GRPC_METHODS or normalized.endswith("/grpc.health.v1.Health/Check"):
        return True
    if attributes:
        rpc_service = str(attributes.get("rpc.service") or "").strip()
        rpc_method = str(attributes.get("rpc.method") or "").strip()
        if rpc_service == "grpc.health.v1.Health" and rpc_method in ("Check", "Watch"):
            return True
    return False


if OTEL_AVAILABLE:
    class _HealthFilteringSampler(Sampler):
        """Delegate sampling while dropping gRPC health check spans."""

        def __init__(self, delegate: Sampler) -> None:
            self._delegate = delegate

        def should_sample(
            self,
            parent_context: Any,
            trace_id: int,
            name: str,
            kind: Any = None,
            attributes: Any = None,
            links: Any = None,
            trace_state: Any = None,
        ) -> SamplingResult:
            attr_map = dict(attributes) if attributes else None
            if is_ignored_grpc_span(name, attr_map):
                return SamplingResult(Decision.DROP)
            return self._delegate.should_sample(
                parent_context,
                trace_id,
                name,
                kind=kind,
                attributes=attributes,
                links=links,
                trace_state=trace_state,
            )

        def get_description(self) -> str:
            return f"HealthFilteringSampler({self._delegate.get_description()})"


def init_telemetry(settings: Settings) -> bool:
    """
    Initialize OpenTelemetry tracing for db-grpc and PostgreSQL (asyncpg).
    MUST be called before creating the asyncpg pool or starting the gRPC server.
    """
    global _provider, _initialized
    if settings.OTEL_LOG_CORRELATION:
        configure_structured_logging(settings.OTEL_SERVICE_NAME)

    if not settings.is_otel_active:
        return False
    if not OTEL_AVAILABLE:
        logger.warning("OTEL is enabled but OpenTelemetry packages are not installed.")
        return False
    if _initialized:
        return True

    resource = Resource.create(
        {
            "service.name": settings.OTEL_SERVICE_NAME,
            "service.version": "1.0.0",
            "deployment.environment": settings.APP_ENV,
        }
    )
    base_sampler = ParentBased(TraceIdRatioBased(settings.OTEL_SAMPLE_RATE))
    sampler = _HealthFilteringSampler(base_sampler)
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

    # Extract W3C traceparent from incoming gRPC metadata and trace PostgreSQL queries
    # without capturing raw SQL bind parameters (which can contain customer PII).
    GrpcAioInstrumentorServer().instrument()
    AsyncPGInstrumentor(capture_parameters=False).instrument()
    if settings.OTEL_LOG_CORRELATION:
        LoggingInstrumentor().instrument(set_logging_format=False)

    _provider = provider
    _initialized = True
    logger.info(
        "OpenTelemetry initialized for db-grpc (service=%s, endpoint_configured=%s, sample_rate=%.2f)",
        settings.OTEL_SERVICE_NAME,
        bool(endpoint),
        settings.OTEL_SAMPLE_RATE,
    )
    return True


def shutdown_telemetry() -> None:
    global _provider
    if _provider is not None:
        try:
            _provider.shutdown()
        except Exception:
            pass
        _provider = None
