from types import SimpleNamespace

from app.crowdsec import CrowdSecDecisionCache, parse_go_duration_seconds
from app.security import (
    EnumerationDetector,
    extract_real_client_ip,
    extract_tenant_claim,
    parse_real_ip_headers,
    parse_trusted_proxy_cidrs,
    sanitize_origin,
    sanitize_route,
)


def _fake_request(peer_host: str, headers: dict[str, str]):
    lower_headers = {k.lower(): v for k, v in headers.items()}
    return SimpleNamespace(
        client=SimpleNamespace(host=peer_host),
        headers=lower_headers,
    )


def test_extract_real_client_ip_ignores_proxy_headers_when_direct() -> None:
    req = _fake_request("203.0.113.10", {"X-Forwarded-For": "1.2.3.4", "CF-Connecting-IP": "5.6.7.8"})
    assert extract_real_client_ip(req, trusted_networks=()) == "203.0.113.10"


def test_extract_real_client_ip_walks_xff_from_right_for_trusted_proxy() -> None:
    trusted = parse_trusted_proxy_cidrs("10.0.0.0/8,172.16.0.0/12")
    req = _fake_request(
        "10.1.2.3",
        {"X-Forwarded-For": "99.99.99.99, 198.51.100.42, 172.16.0.9"},
    )
    assert extract_real_client_ip(req, trusted, parse_real_ip_headers("X-Forwarded-For")) == "198.51.100.42"


def test_sanitize_origin_route_and_tenant_claim() -> None:
    assert sanitize_origin(" https://localhost\r\n ") == "https://localhost"
    assert sanitize_route("get", "/api/customers/123?token=abc") == "GET /api/customers/123"
    assert extract_tenant_claim({"tenant": " acme "}) == "acme"
    assert extract_tenant_claim({}, {"org_id": ["org-7"]}) == "org-7"


def test_enumeration_detector_triggers_once_per_window(monkeypatch) -> None:
    import app.security as security_mod

    now = 5.0  # Simulate freshly booted container with monotonic uptime < window_seconds
    monkeypatch.setattr(security_mod.time, "monotonic", lambda: now)

    detector = EnumerationDetector(threshold=3, window_seconds=60)
    assert detector.record_not_found("198.51.100.5", "sub-1") is False
    assert detector.record_not_found("198.51.100.5", "sub-1") is False
    assert detector.record_not_found("198.51.100.5", "sub-1") is True
    # Suppressed within same cooldown window
    assert detector.record_not_found("198.51.100.5", "sub-1") is False

    # Fires again after the cooldown window passes
    now = 70.0
    assert detector.record_not_found("198.51.100.5", "sub-1") is False
    assert detector.record_not_found("198.51.100.5", "sub-1") is False
    assert detector.record_not_found("198.51.100.5", "sub-1") is True


def test_parse_go_duration_seconds() -> None:
    assert parse_go_duration_seconds("4h0m0s") == 14400.0
    assert parse_go_duration_seconds("1d12h") == 129600.0
    assert parse_go_duration_seconds("invalid") is None


def test_crowdsec_cache_identity_tenant_and_cgnat_ip_toggle() -> None:
    cache_no_ip = CrowdSecDecisionCache(enforce_ip_bans=False)
    cache_no_ip.apply_stream(
        startup=True,
        new_decisions=[
            {"scope": "sub", "value": "user-banned", "duration": "1h", "scenario": "brute_force"},
            {"scope": "tenant", "value": "tenant-banned", "duration": "1h", "scenario": "abuse"},
            {"scope": "ip", "value": "198.51.100.20", "duration": "1h", "scenario": "scan"},
            {"scope": "range", "value": "203.0.113.0/24", "duration": "1h", "scenario": "botnet"},
        ],
        deleted_decisions=[],
    )
    assert cache_no_ip.check_identity(user_id="user-banned") is not None
    assert cache_no_ip.check_identity(tenant="tenant-banned") is not None
    assert cache_no_ip.check_ip("198.51.100.20") is None

    cache_with_ip = CrowdSecDecisionCache(enforce_ip_bans=True)
    cache_with_ip.apply_stream(
        startup=True,
        new_decisions=[
            {"scope": "ip", "value": "198.51.100.20", "duration": "1h", "scenario": "scan"},
            {"scope": "range", "value": "203.0.113.0/24", "duration": "1h", "scenario": "botnet"},
        ],
        deleted_decisions=[],
    )
    assert cache_with_ip.check_ip("198.51.100.20") is not None
    assert cache_with_ip.check_ip("203.0.113.99") is not None
    cache_with_ip.apply_stream(
        new_decisions=[],
        deleted_decisions=[{"scope": "ip", "value": "198.51.100.20"}],
    )
    assert cache_with_ip.check_ip("198.51.100.20") is None
