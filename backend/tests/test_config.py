import pytest

from app.config import parse_custom_headers


def test_parse_custom_headers_accepts_json_and_scalar_lists() -> None:
    assert parse_custom_headers(
        '{"X-Region": " eu ", "X-Features": ["orders", " shoppers "], "X-Enabled": true}'
    ) == {
        "X-Region": "eu",
        "X-Features": "orders,shoppers",
        "X-Enabled": "true",
    }


def test_parse_custom_headers_accepts_delimited_pairs_and_last_case_variant() -> None:
    assert parse_custom_headers("X-Region=eu; x-region:us; X-Mode=fast") == {
        "x-region": "us",
        "X-Mode": "fast",
    }


@pytest.mark.parametrize(
    "headers",
    [
        '{"Host": "example.com"}',
        '{"X-Region": "eu\\nInjected: value"}',
    ],
)
def test_parse_custom_headers_rejects_reserved_headers_and_control_characters(headers: str) -> None:
    with pytest.raises(ValueError):
        parse_custom_headers(headers)


def test_parse_custom_headers_allows_authorization_only_when_enabled() -> None:
    with pytest.raises(ValueError):
        parse_custom_headers('{"Authorization": "Bearer token"}')

    assert parse_custom_headers(
        '{"Authorization": "Bearer token"}', allow_authorization=True
    ) == {"Authorization": "Bearer token"}
