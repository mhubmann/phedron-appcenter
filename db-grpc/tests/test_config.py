import pytest

from app.config import parse_otel_headers


def test_parse_otel_headers_accepts_json_and_trims_values() -> None:
    assert parse_otel_headers('{"X-Trace-Key": " secret ", "X-Tenant": "shop-1"}') == {
        "X-Trace-Key": "secret",
        "X-Tenant": "shop-1",
    }


def test_parse_otel_headers_accepts_delimited_pairs_and_last_case_variant() -> None:
    assert parse_otel_headers("X-Tenant=shop-1; x-tenant:shop-2") == {
        "x-tenant": "shop-2",
    }


@pytest.mark.parametrize(
    "headers",
    [
        '{"Host": "example.com"}',
        '{"X-Trace-Key": "line one\\nline two"}',
        '{"X-Nested": ["not", "scalar"]}',
    ],
)
def test_parse_otel_headers_rejects_invalid_values(headers: str) -> None:
    with pytest.raises(ValueError):
        parse_otel_headers(headers)
