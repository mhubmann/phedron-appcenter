import asyncio
import ipaddress
import logging
import re
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import httpx

from .config import Settings

logger = logging.getLogger("phedron.crowdsec")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_DURATION_PART_RE = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h|d)")
_USER_SCOPES = {"user", "oidc_sub", "sub", "account", "keycloak_sub", "username"}
_TENANT_SCOPES = {"tenant", "tenant_id", "organization", "org", "org_id"}
_IP_SCOPES = {"ip"}
_RANGE_SCOPES = {"range", "cidr"}


def parse_go_duration_seconds(raw: str | None) -> float | None:
    """Parse CrowdSec Go-style duration strings (e.g. '4h0m0s', '30m', '1d12h')."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip().lower()
    if not text:
        return None
    negative = text.startswith("-")
    if negative:
        return 0.0
    total = 0.0
    pos = 0
    for match in _DURATION_PART_RE.finditer(text):
        if match.start() != pos:
            return None
        amount = float(match.group(1))
        unit = match.group(2)
        if unit == "ns":
            total += amount / 1e9
        elif unit in ("us", "µs"):
            total += amount / 1e6
        elif unit == "ms":
            total += amount / 1e3
        elif unit == "s":
            total += amount
        elif unit == "m":
            total += amount * 60.0
        elif unit == "h":
            total += amount * 3600.0
        elif unit == "d":
            total += amount * 86400.0
        pos = match.end()
    if pos != len(text):
        return None
    return total


def _decision_expiry_monotonic(decision: dict[str, Any], now_mono: float) -> float | None:
    until_raw = decision.get("until")
    if isinstance(until_raw, str) and until_raw.strip():
        try:
            iso = until_raw.strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            remaining = (dt - datetime.now(timezone.utc)).total_seconds()
            return now_mono + remaining
        except ValueError:
            pass

    duration_sec = parse_go_duration_seconds(decision.get("duration"))
    if duration_sec is not None:
        return now_mono + duration_sec
    return None


@dataclass(frozen=True)
class BanMatch:
    scope: str
    value: str
    reason: str
    decision_type: str


class CrowdSecDecisionCache:
    """
    In-memory zero-latency cache populated by CrowdSec LAPI /v1/decisions/stream.
    Enforces identity (JWT 'sub') and 'tenant' bans; optional short-lived IP/range
    enforcement can be toggled off for mobile CGNAT deployments.
    """

    def __init__(self, *, enforce_ip_bans: bool = False) -> None:
        self._enforce_ip_bans = enforce_ip_bans
        self._user_bans: dict[str, tuple[float | None, BanMatch]] = {}
        self._tenant_bans: dict[str, tuple[float | None, BanMatch]] = {}
        self._ip_bans: dict[str, tuple[float | None, BanMatch]] = {}
        self._range_bans: dict[str, tuple[IPNetwork, float | None, BanMatch]] = {}

    def clear(self) -> None:
        self._user_bans.clear()
        self._tenant_bans.clear()
        self._ip_bans.clear()
        self._range_bans.clear()

    def apply_stream(
        self,
        *,
        new_decisions: list[dict[str, Any]] | None,
        deleted_decisions: list[dict[str, Any]] | None,
        startup: bool = False,
    ) -> None:
        now = time.monotonic()
        if startup:
            self.clear()

        for decision in deleted_decisions or []:
            self._delete_decision(decision)

        for decision in new_decisions or []:
            self._add_decision(decision, now)

        self._prune_expired(now)

    def _add_decision(self, decision: dict[str, Any], now_mono: float) -> None:
        if not isinstance(decision, dict):
            return
        decision_type = str(decision.get("type") or "").strip().lower()
        if decision_type and decision_type not in ("ban", "captcha"):
            return
        scope = str(decision.get("scope") or "").strip().lower()
        value = str(decision.get("value") or "").strip()
        if not scope or not value:
            return

        expiry = _decision_expiry_monotonic(decision, now_mono)
        if expiry is not None and expiry <= now_mono:
            return

        reason = str(decision.get("scenario") or decision.get("origin") or "crowdsec_decision")[:128]
        match = BanMatch(
            scope=scope,
            value=value,
            reason=reason,
            decision_type=decision_type or "ban",
        )

        if scope in _USER_SCOPES:
            self._user_bans[value] = (expiry, match)
        elif scope in _TENANT_SCOPES:
            self._tenant_bans[value] = (expiry, match)
        elif scope in _IP_SCOPES:
            try:
                normalized = str(ipaddress.ip_address(value))
                self._ip_bans[normalized] = (expiry, match)
            except ValueError:
                return
        elif scope in _RANGE_SCOPES:
            try:
                net = ipaddress.ip_network(value, strict=False)
                self._range_bans[str(net)] = (net, expiry, match)
            except ValueError:
                return

    def _delete_decision(self, decision: dict[str, Any]) -> None:
        if not isinstance(decision, dict):
            return
        scope = str(decision.get("scope") or "").strip().lower()
        value = str(decision.get("value") or "").strip()
        if not scope or not value:
            return

        if scope in _USER_SCOPES:
            self._user_bans.pop(value, None)
        elif scope in _TENANT_SCOPES:
            self._tenant_bans.pop(value, None)
        elif scope in _IP_SCOPES:
            try:
                self._ip_bans.pop(str(ipaddress.ip_address(value)), None)
            except ValueError:
                self._ip_bans.pop(value, None)
        elif scope in _RANGE_SCOPES:
            try:
                self._range_bans.pop(str(ipaddress.ip_network(value, strict=False)), None)
            except ValueError:
                self._range_bans.pop(value, None)

    def _prune_expired(self, now_mono: float) -> None:
        for mapping in (self._user_bans, self._tenant_bans, self._ip_bans):
            expired_keys = [
                k for k, (exp, _m) in mapping.items() if exp is not None and exp <= now_mono
            ]
            for k in expired_keys:
                mapping.pop(k, None)
        expired_ranges = [
            k for k, (_net, exp, _m) in self._range_bans.items() if exp is not None and exp <= now_mono
        ]
        for k in expired_ranges:
            self._range_bans.pop(k, None)

    def check_identity(
        self, *, user_id: str | None = None, tenant: str | None = None
    ) -> BanMatch | None:
        now = time.monotonic()
        if user_id:
            entry = self._user_bans.get(user_id.strip())
            if entry is not None:
                exp, match = entry
                if exp is None or exp > now:
                    return match
                self._user_bans.pop(user_id.strip(), None)
        if tenant:
            entry = self._tenant_bans.get(tenant.strip())
            if entry is not None:
                exp, match = entry
                if exp is None or exp > now:
                    return match
                self._tenant_bans.pop(tenant.strip(), None)
        return None

    def check_ip(self, source_ip: str | None) -> BanMatch | None:
        if not self._enforce_ip_bans or not source_ip:
            return None
        try:
            ip_obj = ipaddress.ip_address(source_ip.strip())
        except ValueError:
            return None

        now = time.monotonic()
        exact = self._ip_bans.get(str(ip_obj))
        if exact is not None:
            exp, match = exact
            if exp is None or exp > now:
                return match
            self._ip_bans.pop(str(ip_obj), None)

        for key, (net, exp, match) in list(self._range_bans.items()):
            if exp is not None and exp <= now:
                self._range_bans.pop(key, None)
                continue
            if ip_obj.version == net.version and ip_obj in net:
                return match
        return None

    @property
    def stats(self) -> dict[str, int]:
        return {
            "users": len(self._user_bans),
            "tenants": len(self._tenant_bans),
            "ips": len(self._ip_bans),
            "ranges": len(self._range_bans),
        }


def _build_lapi_ssl_context(settings: Settings) -> ssl.SSLContext | bool:
    if not settings.CROWDSEC_LAPI_URL.lower().startswith("https://"):
        return False

    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    if ssl.HAS_TLSv1_3 and not settings.TLS_ALLOW_TLS12:
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    else:
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2

    ca_file = settings.CROWDSEC_LAPI_CA_FILE.strip()
    if ca_file:
        if not Path(ca_file).is_file():
            raise FileNotFoundError(f"CROWDSEC_LAPI_CA_FILE does not exist: {ca_file!r}")
        ctx.load_verify_locations(cafile=ca_file)

    cert_file = settings.CROWDSEC_LAPI_CERT_FILE.strip()
    key_file = settings.CROWDSEC_LAPI_KEY_FILE.strip()
    if cert_file or key_file:
        if not (cert_file and key_file and Path(cert_file).is_file() and Path(key_file).is_file()):
            raise FileNotFoundError(
                "Both CROWDSEC_LAPI_CERT_FILE and CROWDSEC_LAPI_KEY_FILE must exist for CrowdSec mTLS."
            )
        ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)

    return ctx


class CrowdSecLapiClient:
    """
    Background FAIL-OPEN poller for CrowdSec Local API GET /v1/decisions/stream.
    Supports mTLS client certificates (preferred) and optional X-Api-Key fallback.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cache = CrowdSecDecisionCache(enforce_ip_bans=settings.CROWDSEC_ENFORCE_IP_BANS)
        self._task: asyncio.Task[None] | None = None
        self._startup_done = False
        self._client: httpx.AsyncClient | None = None
        self._enabled = bool(
            settings.CROWDSEC_ENABLED and settings.CROWDSEC_LAPI_URL.strip()
        )
        self._healthy = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def healthy(self) -> bool:
        return self._healthy

    @property
    def cache(self) -> CrowdSecDecisionCache:
        return self._cache

    def _build_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        api_key = self._settings.CROWDSEC_LAPI_API_KEY.strip()
        if api_key:
            headers["X-Api-Key"] = api_key
        return headers

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            verify = _build_lapi_ssl_context(self._settings)
            self._client = httpx.AsyncClient(
                base_url=self._settings.CROWDSEC_LAPI_URL.rstrip("/"),
                timeout=self._settings.CROWDSEC_TIMEOUT_SECONDS,
                verify=verify if verify is not False else True,
                headers=self._build_headers(),
            )
        return self._client

    async def poll_once(self) -> bool:
        if not self._enabled:
            return False
        startup = not self._startup_done
        try:
            client = self._ensure_client()
            resp = await client.get(
                "/v1/decisions/stream",
                params={"startup": "true" if startup else "false"},
            )
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise ValueError("CrowdSec stream response is not a JSON object")
            self._cache.apply_stream(
                new_decisions=payload.get("new"),
                deleted_decisions=payload.get("deleted"),
                startup=startup,
            )
            self._startup_done = True
            self._healthy = True
            return True
        except Exception as exc:
            # FAIL-OPEN: never crash the app or block legitimate traffic if LAPI is unreachable.
            self._healthy = False
            logger.warning(
                "CrowdSec LAPI stream sync failed (failing open): %s",
                f"{type(exc).__name__}: {exc}",
            )
            return False

    async def _poll_loop(self) -> None:
        base_interval = max(2.0, float(self._settings.CROWDSEC_STREAM_INTERVAL_SECONDS))
        backoff = base_interval
        while True:
            ok = await self.poll_once()
            if ok:
                backoff = base_interval
                await asyncio.sleep(base_interval)
            else:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 60.0)

    def start(self) -> None:
        if not self._enabled or self._task is not None:
            return
        logger.info(
            "Starting CrowdSec LAPI stream sync (interval=%.1fs, timeout=%.1fs, enforce_ip_bans=%s, mtls=%s)",
            self._settings.CROWDSEC_STREAM_INTERVAL_SECONDS,
            self._settings.CROWDSEC_TIMEOUT_SECONDS,
            self._settings.CROWDSEC_ENFORCE_IP_BANS,
            bool(self._settings.CROWDSEC_LAPI_CERT_FILE and self._settings.CROWDSEC_LAPI_KEY_FILE),
        )
        self._task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None
