import json
import logging

from app.logging_config import (
    NDJSONFormatter,
    _MaxLevelFilter,
    format_rfc3339_utc,
    normalize_log_level,
    set_trace_context_provider,
)


def test_normalize_log_level_aliases_and_fallback() -> None:
    assert normalize_log_level("warn") == "WARNING"
    assert normalize_log_level("fatal") == "CRITICAL"
    assert normalize_log_level(" debug ") == "DEBUG"
    assert normalize_log_level("unknown") == "INFO"


def test_format_rfc3339_utc_uses_trailing_z() -> None:
    ts = format_rfc3339_utc(1700000000.123)
    assert ts.endswith("Z")
    assert "T" in ts


def test_ndjson_formatter_emits_standardized_fields_and_strips_query_string() -> None:
    formatter = NDJSONFormatter(service_name="phedron-backend")
    set_trace_context_provider(lambda: ("abc123", "def456"))
    try:
        record = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='%s - "%s %s HTTP/%s" %d',
            args=("127.0.0.1:5000", "GET", "/api/simulations?token=secret", "1.1", 200),
            exc_info=None,
        )
        line = formatter.format(record)
        assert "\n" not in line
        payload = json.loads(line)
        assert payload["service"] == "phedron-backend"
        assert payload["level"] == "INFO"
        assert payload["timestamp"].endswith("Z")
        assert payload["http_path"] == "/api/simulations"
        assert "token=secret" not in line
        assert payload["message"] == "GET /api/simulations 200"
        assert payload["trace_id"] == "abc123"
        assert payload["span_id"] == "def456"
    finally:
        set_trace_context_provider(None)


def test_max_level_filter_routes_warnings_out_of_stdout() -> None:
    flt = _MaxLevelFilter(logging.WARNING)
    info_rec = logging.LogRecord("t", logging.INFO, __file__, 1, "ok", (), None)
    warn_rec = logging.LogRecord("t", logging.WARNING, __file__, 1, "warn", (), None)
    assert flt.filter(info_rec) is True
    assert flt.filter(warn_rec) is False
