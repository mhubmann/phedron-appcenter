import ipaddress
import json
import logging
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import httpx
from fastapi import Request

from .logging_config import get_current_trace_context

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_EVENT_NAME_RE = re.compile(r"[^a-z0-9_]+")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_SECURITY_FILE_LOCK = threading.Lock()
_SECURITY_STREAM_LOCK = threading.Lock()

logger = logging.getLogger("phedron.security")


def _format_security_timestamp(epoch_seconds: float | None = None) -> str:
    """RFC 3339 UTC timestamp with second precision (e.g. 2026-12-21T00:00:00Z)."""
    ts = time.time() if epoch_seconds is None else epoch_seconds
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_trusted_proxy_cidrs(raw_cidrs: str) -> tuple[IPNetwork, ...]:
    networks: list[IPNetwork] = []
    for chunk in (raw_cidrs or "").split(","):
        cleaned = chunk.strip()
        if not cleaned:
            continue
        networks.append(ipaddress.ip_network(cleaned, strict=False))
    return tuple(networks)


def parse_real_ip_headers(raw_headers: str) -> tuple[str, ...]:
    headers: list[str] = []
    seen: set[str] = set()
    for chunk in (raw_headers or "").split(","):
        cleaned = chunk.strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            headers.append(cleaned)
    return tuple(headers) or ("cf-connecting-ip", "x-forwarded-for")


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    # Strip bracketed IPv6 or optional port if present (e.g. [::1]:8080)
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        candidate = candidate.split(":", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _is_trusted_peer(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    trusted_networks: tuple[IPNetwork, ...],
) -> bool:
    for net in trusted_networks:
        if ip_obj.version == net.version and ip_obj in net:
            return True
    return False


def extract_real_client_ip(
    request: Request,
    trusted_networks: tuple[IPNetwork, ...],
    header_order: tuple[str, ...] = ("cf-connecting-ip", "x-forwarded-for"),
) -> str:
    """
    Extract the end-user IP from reverse-proxy headers ONLY when the direct
    socket peer matches configured trusted proxy CIDRs.
    Walks X-Forwarded-For from right to left so client-spoofed left entries
    cannot override the real address.
    """
    peer_host = request.client.host if request.client and request.client.host else ""
    peer_ip = _parse_ip(peer_host)
    if peer_ip is None:
        return "unknown"

    if not trusted_networks or not _is_trusted_peer(peer_ip, trusted_networks):
        return str(peer_ip)

    for header_name in header_order:
        raw_val = request.headers.get(header_name)
        if not raw_val:
            continue
        if header_name == "cf-connecting-ip":
            cf_ip = _parse_ip(raw_val)
            if cf_ip is not None:
                return str(cf_ip)
        elif header_name == "x-forwarded-for":
            parts = [p.strip() for p in raw_val.split(",") if p.strip()]
            fallback_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
            for part in reversed(parts):
                hop_ip = _parse_ip(part)
                if hop_ip is None:
                    continue
                if fallback_ip is None:
                    fallback_ip = hop_ip
                if not _is_trusted_peer(hop_ip, trusted_networks):
                    return str(hop_ip)
            if fallback_ip is not None:
                return str(fallback_ip)
        else:
            generic_ip = _parse_ip(raw_val)
            if generic_ip is not None:
                return str(generic_ip)

    return str(peer_ip)


def sanitize_origin(raw_origin: str | None) -> str | None:
    if not raw_origin:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", raw_origin).strip()
    if not cleaned:
        return None
    return cleaned[:256]


def sanitize_route(method: str, path: str) -> str:
    clean_method = _CONTROL_CHARS_RE.sub("", (method or "UNKNOWN")).strip().upper()[:16]
    clean_path = _CONTROL_CHARS_RE.sub("", (path or "/")).split("?", 1)[0].strip()[:256]
    if not clean_path.startswith("/"):
        clean_path = f"/{clean_path}"
    return f"{clean_method} {clean_path}"


def normalize_security_event_name(name: str) -> str:
    lowered = _EVENT_NAME_RE.sub("_", (name or "security_event").strip().lower()).strip("_")
    return lowered[:64] or "security_event"


def normalize_user_id_for_log(raw_sub: str | None) -> str | None:
    if not raw_sub:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", str(raw_sub)).strip()
    if not cleaned or cleaned.lower() == "n/a":
        return None
    return cleaned[:128]


def emit_security_event(
    *,
    service_name: str,
    source_ip: str,
    user_id: str | None,
    origin: str | None,
    event: str,
    route: str,
    status_code: int,
    level: str = "WARNING",
    security_log_file: str = "",
    detail: str | None = None,
) -> dict[str, Any]:
    """
    Emit a single-line structured security JSON record matching the canonical
    CrowdSec ingestion schema to stdout (and optionally SECURITY_LOG_FILE).
    Never logs raw bearer tokens, passwords, names, emails, or query strings.
    """
    normalized_level = level.strip().upper() if level else "WARNING"
    if normalized_level not in {"INFO", "WARNING", "ERROR", "CRITICAL"}:
        normalized_level = "WARNING"

    record: dict[str, Any] = {
        "timestamp": _format_security_timestamp(),
        "source_ip": (source_ip or "unknown").strip()[:64],
        "user_id": normalize_user_id_for_log(user_id),
        "origin": sanitize_origin(origin),
        "event": normalize_security_event_name(event),
        "route": _CONTROL_CHARS_RE.sub("", route).strip()[:280],
        "status": int(status_code),
        "service": (service_name or "phedron-backend").strip() or "phedron-backend",
        "level": normalized_level,
    }
    if detail:
        record["message"] = _CONTROL_CHARS_RE.sub(" ", detail).strip()[:240]

    trace_id, span_id = get_current_trace_context()
    if trace_id:
        record["trace_id"] = trace_id
    if span_id:
        record["span_id"] = span_id

    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))

    with _SECURITY_STREAM_LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    if security_log_file:
        try:
            target = Path(security_log_file)
            target.parent.mkdir(parents=True, exist_ok=True)
            with _SECURITY_FILE_LOCK:
                with target.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        except OSError as exc:
            logger.warning("Failed writing security event to %s: %s", security_log_file, exc)

    return record


class EnumerationDetector:
    """
    Sliding-window detector for repeated 404 lookups on resource endpoints
    (e.g. /api/customers/{id}, /api/simulations/{id}) to flag ID enumeration.
    """

    def __init__(self, threshold: int = 10, window_seconds: int = 60, max_keys: int = 5000) -> None:
        self._threshold = max(2, threshold)
        self._window_seconds = max(10, window_seconds)
        self._max_keys = max(100, max_keys)
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._last_alert: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def record_not_found(self, source_ip: str, user_id: str | None) -> bool:
        key = (source_ip or "unknown", user_id or "")
        now = time.monotonic()
        cutoff = now - self._window_seconds

        with self._lock:
            if len(self._hits) >= self._max_keys and key not in self._hits:
                self._hits.clear()
                self._last_alert.clear()

            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            bucket.append(now)

            if len(bucket) >= self._threshold:
                last = self._last_alert.get(key)
                if last is None or now - last >= self._window_seconds:
                    self._last_alert[key] = now
                    return True
        return False


def extract_tenant_claim(claims: dict[str, Any] | None, userinfo: dict[str, Any] | None = None) -> str | None:
    """Extract an opaque tenant/organization identifier if present in JWT or UserInfo."""
    for source in (claims or {}, userinfo or {}):
        for key in ("tenant", "tenant_id", "organization", "org_id"):
            val = source.get(key)
            if isinstance(val, str):
                cleaned = _CONTROL_CHARS_RE.sub("", val).strip()
                if cleaned:
                    return cleaned[:128]
            elif isinstance(val, list) and val and isinstance(val[0], str):
                cleaned = _CONTROL_CHARS_RE.sub("", val[0]).strip()
                if cleaned:
                    return cleaned[:128]
    return None


async def verify_play_integrity_token(
    *,
    token: str | None,
    verify_url: str,
    timeout_seconds: float = 3.0,
) -> tuple[bool, str]:
    """
    Optional Google Play Integrity verification hook.
    Returns (is_valid, reason). When verify_url is unset, only checks token presence
    and minimal length so deployments without a verifier endpoint stay explicit.
    """
    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) < 16:
        return False, "missing_or_malformed_integrity_token"
    if not verify_url:
        return False, "play_integrity_verify_url_not_configured"
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(
                verify_url,
                json={"integrity_token": cleaned},
                headers={"Accept": "application/json"},
            )
        if resp.status_code != 200:
            return False, f"integrity_verifier_http_{resp.status_code}"
        data = resp.json()
        if bool(data.get("valid")):
            return True, "ok"
        return False, str(data.get("reason") or "integrity_verdict_rejected")
    except Exception as exc:
        return False, f"integrity_verifier_error:{type(exc).__name__}"
