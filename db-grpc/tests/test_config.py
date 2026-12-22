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


def test_settings_normalizes_asyncpg_dsn_and_redacts_repr(tmp_path) -> None:
    from app.config import Settings

    dsn_file = tmp_path / "postgres_dsn"
    dsn_file.write_text("postgresql+asyncpg://oms:supersecret@db:5432/phedron\n", encoding="utf-8")

    cfg = Settings(
        _env_file=None,
        POSTGRES_DSN="",
        POSTGRES_DSN_FILE=str(dsn_file),
        OTEL_EXPORTER_OTLP_ENDPOINT="http://otel-collector:4318/",
        OTEL_EXPORTER_OTLP_HEADERS='{"X-Api-Key": "tok-123"}',
    )
    assert cfg.asyncpg_dsn == "postgresql://oms:supersecret@db:5432/phedron"
    assert cfg.otel_traces_endpoint == "http://otel-collector:4318/v1/traces"
    assert cfg.otel_exporter_headers == {"X-Api-Key": "tok-123"}
    assert "supersecret" not in repr(cfg)
    assert "tok-123" not in repr(cfg)


def test_settings_missing_required_dsn_fails_fast(tmp_path) -> None:
    from app.config import Settings

    with pytest.raises(ValueError, match="POSTGRES_DSN"):
        Settings(
            _env_file=None,
            POSTGRES_DSN="",
            POSTGRES_DSN_FILE="",
            SECRETS_DIR=str(tmp_path),
        )


def test_settings_effective_service_name_prefers_service_name() -> None:
    from app.config import Settings

    cfg = Settings(
        _env_file=None,
        POSTGRES_DSN="postgresql://oms:pw@db:5432/phedron",
        SERVICE_NAME="custom-db-grpc",
        OTEL_SERVICE_NAME="otel-db-grpc",
    )
    assert cfg.effective_service_name == "custom-db-grpc"

