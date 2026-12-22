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


def _base_settings_kwargs(**overrides):
    data = {
        "_env_file": None,
        "KEYCLOAK_URL": "https://sso.example.com",
        "KEYCLOAK_REALM": "order-manager",
        "KEYCLOAK_CLIENT_ID": "order-manager-pwa",
        "OMS_API_BASE_URL": "https://oms.internal.example.com/v9",
        "OMS_OAUTH_TOKEN_URL": "https://sso.internal.example.com/token",
        "OMS_CLIENT_ID": "oms-client",
        "OMS_CLIENT_SECRET": "test-secret",
    }
    data.update(overrides)
    return data


def test_settings_reads_redis_url_from_file_and_validates_scheme(tmp_path) -> None:
    from app.config import Settings

    secret_file = tmp_path / "redis_url"
    secret_file.write_text("rediss://user:pass@redis.internal:6380/0\n", encoding="utf-8")
    cfg = Settings(**_base_settings_kwargs(REDIS_URL="", REDIS_URL_FILE=str(secret_file)))
    assert cfg.REDIS_URL == "rediss://user:pass@redis.internal:6380/0"
    assert "pass" not in repr(cfg)

    with pytest.raises(ValueError, match="REDIS_URL must start with"):
        Settings(**_base_settings_kwargs(REDIS_URL="http://redis.internal:6379/0"))


def test_settings_enforces_split_brain_guard_and_collision_policy() -> None:
    from app.config import Settings

    with pytest.raises(ValueError, match="split-brain"):
        Settings(**_base_settings_kwargs(DEPLOYMENT_REPLICAS=2, REDIS_URL=""))

    with pytest.raises(ValueError, match="split-brain"):
        Settings(**_base_settings_kwargs(COLLISION_REQUIRE_REDIS=True, REDIS_URL=""))

    with pytest.raises(ValueError, match="COLLISION_DEFAULT_POLICY"):
        Settings(**_base_settings_kwargs(COLLISION_DEFAULT_POLICY="drop_all"))

    cfg = Settings(
        **_base_settings_kwargs(
            DEPLOYMENT_REPLICAS=2,
            REDIS_URL="redis://redis.internal:6379/0",
            COLLISION_DEFAULT_POLICY="single-winner",
        )
    )
    assert cfg.COLLISION_DEFAULT_POLICY == "single_winner"


def test_settings_rejects_wildcard_cors_and_unsafe_prod_tls() -> None:
    from app.config import Settings

    with pytest.raises(ValueError, match="wildcard"):
        Settings(**_base_settings_kwargs(CORS_ORIGINS="https://app.example.com,*"))

    with pytest.raises(ValueError, match="TLS_SKIP_ISSUER_VALIDATION"):
        Settings(**_base_settings_kwargs(APP_ENV="production", TLS_SKIP_ISSUER_VALIDATION=True))

    with pytest.raises(ValueError, match="TLS_CA_FILE"):
        Settings(**_base_settings_kwargs(TLS_REQUIRE_CLIENT_CERT=True, TLS_CA_FILE=""))

    with pytest.raises(ValueError):
        Settings(**_base_settings_kwargs(TRUSTED_PROXY_CIDRS="not-a-cidr"))


def test_settings_accepts_capacitor_origins_and_strips_trailing_slashes() -> None:
    from app.config import Settings

    cfg = Settings(
        **_base_settings_kwargs(
            KEYCLOAK_URL="https://sso.example.com/",
            CORS_ORIGINS="https://localhost,capacitor://localhost/",
            TRUSTED_PROXY_CIDRS="10.0.0.0/8, 172.16.0.0/12",
        )
    )
    assert cfg.KEYCLOAK_URL == "https://sso.example.com"
    assert cfg.cors_origin_list == ["https://localhost", "capacitor://localhost"]

