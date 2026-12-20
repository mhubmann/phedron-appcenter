import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, Callable

TraceContextProvider = Callable[[], tuple[str, str]]

_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_trace_context_provider: TraceContextProvider | None = None


def normalize_log_level(level: str | None, default: str = "INFO") -> str:
    candidate = (level or "").strip().upper()
    if candidate == "WARN":
        return "WARNING"
    if candidate == "FATAL":
        return "CRITICAL"
    if candidate in _VALID_LOG_LEVELS:
        return candidate
    return default


def format_rfc3339_utc(epoch_seconds: float) -> str:
    """Format a POSIX timestamp as RFC 3339 UTC with millisecond precision (trailing 'Z')."""
    dt = datetime.fromtimestamp(epoch_seconds, tz=timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def set_trace_context_provider(provider: TraceContextProvider | None) -> None:
    """Optionally attach an OpenTelemetry (trace_id, span_id) callback without coupling logging to OTel."""
    global _trace_context_provider
    _trace_context_provider = provider


class _MaxLevelFilter(logging.Filter):
    """Allow log records strictly below WARNING onto stdout so WARNING+ goes exclusively to stderr."""

    def __init__(self, max_level_exclusive: int) -> None:
        super().__init__()
        self._max_level_exclusive = max_level_exclusive

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < self._max_level_exclusive


class NDJSONFormatter(logging.Formatter):
    """
    Formats log records as compact single-line NDJSON (one JSON object per line)
    with standardized field names independent of OpenTelemetry:
      - timestamp (RFC 3339 UTC, e.g. 2026-12-20T07:15:00.123Z)
      - level     (DEBUG | INFO | WARNING | ERROR | CRITICAL)
      - service   (container service identifier)
      - message   (human-readable message)
    Optional fields are added only when present (logger, trace_id, span_id, exception).
    """

    def __init__(self, service_name: str = "phedron-db-grpc") -> None:
        super().__init__()
        self._service_name = (service_name or "phedron-db-grpc").strip() or "phedron-db-grpc"

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": format_rfc3339_utc(record.created),
            "level": normalize_log_level(record.levelname),
            "service": self._service_name,
            "message": record.getMessage(),
            "logger": record.name,
        }

        if _trace_context_provider is not None:
            try:
                trace_id, span_id = _trace_context_provider()
            except Exception:
                trace_id, span_id = "", ""
            if trace_id:
                payload["trace_id"] = trace_id
            if span_id:
                payload["span_id"] = span_id

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_ndjson_logging(service_name: str, log_level: str = "INFO") -> None:
    """
    Configure root Python logging to write single-line NDJSON unconditionally:
      - DEBUG / INFO        -> stdout
      - WARNING / ERROR / CRITICAL -> stderr
    Works independently of whether OpenTelemetry is enabled or installed.
    """
    normalized = normalize_log_level(log_level)
    level_num = getattr(logging, normalized, logging.INFO)

    formatter = NDJSONFormatter(service_name)

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(level_num)
    stdout_handler.addFilter(_MaxLevelFilter(logging.WARNING))
    stdout_handler.setFormatter(formatter)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(max(level_num, logging.WARNING))
    stderr_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level_num)
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(stdout_handler)
    root.addHandler(stderr_handler)
