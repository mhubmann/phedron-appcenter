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


def get_current_trace_context() -> tuple[str, str]:
    """Return active (trace_id, span_id) when OTel correlation is attached, else ('', '')."""
    if _trace_context_provider is None:
        return "", ""
    try:
        return _trace_context_provider()
    except Exception:
        return "", ""


def _strip_query_string(raw_path: str) -> str:
    """Drop URL query strings from access logs so tokens or PII in query params are never logged."""
    q_idx = raw_path.find("?")
    return raw_path[:q_idx] if q_idx != -1 else raw_path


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
    Optional fields are added only when present (logger, http_*, trace_id, span_id, exception).
    """

    def __init__(self, service_name: str = "phedron-backend") -> None:
        super().__init__()
        self._service_name = (service_name or "phedron-backend").strip() or "phedron-backend"

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": format_rfc3339_utc(record.created),
            "level": normalize_log_level(record.levelname),
            "service": self._service_name,
            "message": record.getMessage(),
            "logger": record.name,
        }

        if (
            record.name == "uvicorn.access"
            and isinstance(record.args, tuple)
            and len(record.args) >= 5
        ):
            client_addr, method, full_path, _http_version, status_code = record.args[:5]
            safe_path = _strip_query_string(str(full_path))
            payload["remote_addr"] = str(client_addr)
            payload["http_method"] = str(method)
            payload["http_path"] = safe_path
            try:
                payload["http_status"] = int(status_code)
            except (TypeError, ValueError):
                payload["http_status"] = str(status_code)
            payload["message"] = f"{payload['http_method']} {safe_path} {payload['http_status']}"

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


def _build_split_handlers(service_name: str, level_num: int) -> list[logging.Handler]:
    formatter = NDJSONFormatter(service_name)

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(level_num)
    stdout_handler.addFilter(_MaxLevelFilter(logging.WARNING))
    stdout_handler.setFormatter(formatter)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(max(level_num, logging.WARNING))
    stderr_handler.setFormatter(formatter)

    return [stdout_handler, stderr_handler]


def configure_ndjson_logging(service_name: str, log_level: str = "INFO") -> None:
    """
    Configure root Python logging to write single-line NDJSON unconditionally:
      - DEBUG / INFO        -> stdout
      - WARNING / ERROR / CRITICAL -> stderr
    Works independently of whether OpenTelemetry is enabled or installed.
    """
    normalized = normalize_log_level(log_level)
    level_num = getattr(logging, normalized, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level_num)
    for existing in list(root.handlers):
        root.removeHandler(existing)
    for handler in _build_split_handlers(service_name, level_num):
        root.addHandler(handler)


def build_uvicorn_log_config(service_name: str, log_level: str = "INFO") -> dict[str, Any]:
    """Return a uvicorn dictConfig using the standardized NDJSON formatter and stdout/stderr split."""
    normalized = normalize_log_level(log_level)
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "stdout_only": {
                "()": _MaxLevelFilter,
                "max_level_exclusive": logging.WARNING,
            },
        },
        "formatters": {
            "ndjson": {
                "()": NDJSONFormatter,
                "service_name": service_name,
            },
        },
        "handlers": {
            "stdout": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
                "level": normalized,
                "filters": ["stdout_only"],
                "formatter": "ndjson",
            },
            "stderr": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
                "level": "WARNING",
                "formatter": "ndjson",
            },
        },
        "root": {
            "level": normalized,
            "handlers": ["stdout", "stderr"],
        },
        "loggers": {
            "uvicorn": {
                "level": normalized,
                "handlers": ["stdout", "stderr"],
                "propagate": False,
            },
            "uvicorn.error": {
                "level": normalized,
                "handlers": ["stdout", "stderr"],
                "propagate": False,
            },
            "uvicorn.access": {
                "level": normalized,
                "handlers": ["stdout", "stderr"],
                "propagate": False,
            },
        },
    }
