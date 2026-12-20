import json
import logging
from typing import Any
from .config import Settings
from .logging_config import (
    NDJSONFormatter,
    configure_ndjson_logging,
    set_trace_context_provider,
)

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


# Backward-compatible alias for the OTel-independent NDJSON formatter.
TraceCorrelatedJsonFormatter = NDJSONFormatter


def configure_structured_logging(service_name: str, log_level: str = "INFO") -> None:
    configure_ndjson_logging(service_name, log_level)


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
    configure_ndjson_logging(settings.effective_service_name, settings.LOG_LEVEL)
    if settings.OTEL_LOG_CORRELATION and settings.is_otel_active and OTEL_AVAILABLE:
        set_trace_context_provider(lambda: (get_current_trace_id(), get_current_span_id()))
    else:
        set_trace_context_provider(None)

    if not settings.is_otel_active:
        return False
    if not OTEL_AVAILABLE:
        logger.warning("OTEL is enabled but OpenTelemetry packages are not installed.")
        return False
    if _initialized:
        return True

    resource = Resource.create(
        {
            "service.name": settings.effective_service_name,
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
        settings.effective_service_name,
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
