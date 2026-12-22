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
    assert normalize_log_level("info") == "INFO"
    assert normalize_log_level("bogus") == "INFO"


def test_ndjson_formatter_outputs_rfc3339_and_optional_trace_fields() -> None:
    formatter = NDJSONFormatter(service_name="phedron-db-grpc")
    set_trace_context_provider(lambda: ("trace-xyz", "span-123"))
    try:
        record = logging.LogRecord(
            name="phedron.db_grpc.server",
            level=logging.ERROR,
            pathname=__file__,
            lineno=10,
            msg="query failed",
            args=(),
            exc_info=None,
        )
        line = formatter.format(record)
        assert "\n" not in line
        payload = json.loads(line)
        assert payload["timestamp"] == format_rfc3339_utc(record.created)
        assert payload["timestamp"].endswith("Z")
        assert payload["level"] == "ERROR"
        assert payload["service"] == "phedron-db-grpc"
        assert payload["message"] == "query failed"
        assert payload["trace_id"] == "trace-xyz"
        assert payload["span_id"] == "span-123"
    finally:
        set_trace_context_provider(None)


def test_max_level_filter_splits_stdout_and_stderr() -> None:
    flt = _MaxLevelFilter(logging.WARNING)
    info_rec = logging.LogRecord("t", logging.INFO, __file__, 1, "ok", (), None)
    err_rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", (), None)
    assert flt.filter(info_rec) is True
    assert flt.filter(err_rec) is False
